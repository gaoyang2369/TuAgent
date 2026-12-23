from contextlib import asynccontextmanager
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import delete, func, null
from sqlalchemy.orm import defer
from tuagent.messages import _validate_history
from tuagent.session import _message, _record

from app.core.errors import AppError, not_found
from app.models.tables import DiagnosisRecord, Message, Session
from app.schemas.conversations import HistoryPage, SessionDetail, SessionInfo, Window
from app.services.ownership import require_owner, user_scoped_query
from app.services.permission_service import (
    get_access_policy,
    manual_scope_for,
    require_history_access,
    require_source_access,
)


async def paginate(db, query, page, size):
    count = await db.scalar(
        query.order_by(None).with_only_columns(func.count(), maintain_column_froms=True)
    )
    rows = await db.scalars(query.offset((page - 1) * size).limit(size))
    return {"items": rows.all(), "total": count, "page": page, "page_size": size}


def session_key(sid):
    # MySQL compares UUID columns case-insensitively. Locks use the canonical key.
    try:
        return str(UUID(sid))
    except ValueError as exc:
        raise not_found() from exc


async def active_session(db, user, sid):
    session = await require_owner(db, Session, session_key(sid), user)
    if session.is_archived:
        raise not_found()
    return session


async def sessions(db, user, q, page, size):
    query = user_scoped_query(Session, user).where(Session.is_archived.is_(False))
    if q:
        query = query.where(Session.title.icontains(q, autoescape=True))
    return await paginate(
        db, query.order_by(Session.updated_at.desc(), Session.id), page, size
    )


async def history(db, user, sid):
    stmt = (
        user_scoped_query(Message, user)
        .where(Message.session_id == sid)
        .order_by(Message.seq_no)
    )
    return (await db.scalars(stmt)).all()


def db_messages_to_tuagent(rows):
    messages = tuple(
        _message(
            {
                "type": row.role,
                "content": row.content,
                "tool_calls": row.tool_calls_json,
                "tool_call_id": row.tool_call_id,
                "is_error": row.is_error,
                "error_code": row.error_code,
                "details": row.details_json,
            }
        )
        for row in rows
    )
    _validate_history(messages)
    return messages


def tuagent_messages_to_db(messages, sid, run_id, first_seq):
    _validate_history(messages)
    rows = []
    names = {}
    for seq, message in enumerate(messages, first_seq):
        data = _record(message)
        calls = data.get("tool_calls")
        if calls is not None:
            names = {call["id"]: call["name"] for call in calls}
        call_id = data.get("tool_call_id")
        rows.append(
            Message(
                session_id=sid,
                run_id=run_id,
                seq_no=seq,
                role=data["type"],
                content=data["content"],
                tool_calls_json=calls,
                tool_call_id=call_id,
                tool_name=names.get(call_id),
                is_error=data.get("is_error", False),
                error_code=data.get("error_code"),
                details_json=data.get("details"),
            )
        )
    return rows


async def authorized_session(db, user, sid):
    session = await active_session(db, user, sid)
    policy = await get_access_policy(db, user)
    await require_history_access(db, user, session.id, policy)
    if session.default_source:
        require_source_access(policy, session.default_source)
    if session.manual_scope == "private":
        manual_scope_for(policy, "private", session.manual_scope)
    return session, policy


def history_cursor(row):
    identity = row.run_id or f"legacy-{row.id}"
    return f"{row.seq_no}:{identity}"


async def history_page(db, user, sid, turns, before=None, after=None):
    session, _ = await authorized_session(db, user, sid)
    if turns is None or (before and after):
        raise AppError(400, "VALIDATION_ERROR", "需指定 turns，且只能选择一种翻页方向")
    query = user_scoped_query(Message, user).where(Message.session_id == session.id)
    cursor = before or after
    replaced = False
    if cursor:
        seq = int(cursor.split(":")[0])
        anchor = (
            await db.execute(
                query.with_only_columns(
                    Message.id, Message.seq_no, Message.run_id, Message.role
                ).where(Message.seq_no == seq)
            )
        ).first()
        if not anchor or history_cursor(anchor) != cursor:
            # Reset can reuse both the sequence and SQLite integer primary keys.
            replaced = True
            before = after = None
        elif before:
            if anchor.role != "user":
                raise AppError(400, "VALIDATION_ERROR", "上翻游标须位于用户轮首")
            query = query.where(Message.seq_no < seq)
        else:
            query = query.where(Message.seq_no > seq)

    has_older = False
    if not after:
        # Only pull sequence numbers until the exact turn boundary is known.
        starts = (
            await db.scalars(
                query.with_only_columns(Message.seq_no)
                .where(Message.role == "user")
                .order_by(Message.seq_no.desc())
                .limit(turns + 1)
            )
        ).all()
        has_older = len(starts) > turns
        if has_older:
            query = query.where(Message.seq_no >= starts[turns - 1])

    rows = (await db.scalars(query.order_by(Message.seq_no))).all()
    if after and rows and rows[0].role == "tool_result":
        raise AppError(400, "VALIDATION_ERROR", "增量游标不能拆分工具批次")
    latest = None if before or not rows else history_cursor(rows[-1])
    return HistoryPage(
        **SessionInfo.model_validate(session).model_dump(),
        messages=rows,
        older_cursor=history_cursor(rows[0]) if has_older else None,
        latest_cursor=latest or after,
        replaced=replaced,
    )


async def detail(db, user, sid):
    session, policy = await authorized_session(db, user, sid)
    records = (
        user_scoped_query(DiagnosisRecord, user)
        .where(
            DiagnosisRecord.session_id == session.id,
            DiagnosisRecord.table_name.in_(policy.allowed_sources),
            "diagnosis:read_own" in policy.capabilities,
        )
        .options(
            defer(DiagnosisRecord.record_json), defer(DiagnosisRecord.markdown_report)
        )
        .order_by(DiagnosisRecord.created_at.desc(), DiagnosisRecord.id)
    )
    return SessionDetail(
        **SessionInfo.model_validate(session).model_dump(),
        messages=await history(db, user, session.id),
        diagnosis_records=(await db.scalars(records)).all(),
    )


def session_window(session):
    return Window(
        mode=session.default_window_mode,
        last_seconds=session.default_last_seconds,
        start_ms=session.default_start_ms,
        end_ms=session.default_end_ms,
    )


async def apply_changes(db, user, session, data):
    changes = data.model_dump(exclude_unset=True)
    policy = await get_access_policy(db, user)
    if data.default_source:
        require_source_access(policy, data.default_source)
    changes["manual_scope"] = manual_scope_for(
        policy, data.manual_scope, session.manual_scope
    )
    mode = changes.get("default_window_mode", session.default_window_mode)
    if mode != session.default_window_mode:
        session.default_last_seconds = 3600 if mode == "last_seconds" else None
        session.default_start_ms = session.default_end_ms = None
    for key, value in changes.items():
        setattr(session, key, value)
    try:
        session_window(session)
    except ValidationError as exc:
        raise AppError(400, "VALIDATION_ERROR", "时间窗模式与参数不匹配") from exc


async def create(db, user, data):
    session = Session(
        user_id=user.id,
        default_window_mode="none",
        default_last_seconds=None,
        manual_scope="all",
    )
    await apply_changes(db, user, session, data)
    # Explicit NULL must override the DDL default (3600) for range/none.
    if session.default_last_seconds is None:
        session.default_last_seconds = null()
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session


@asynccontextmanager
async def edit_session(db, user, sid, registry):
    sid = session_key(sid)
    async with registry.guard(sid):
        # Start a new snapshot after acquiring the gate (MySQL REPEATABLE READ).
        await db.commit()
        session = await active_session(db, user, sid)
        yield session
        await db.commit()
        await db.refresh(session)


async def update(db, user, sid, registry, data):
    async with edit_session(db, user, sid, registry) as session:
        await apply_changes(db, user, session, data)
    return session


async def reset(db, user, sid, registry):
    async with edit_session(db, user, sid, registry) as session:
        registry.require_idle(session.id)
        owned_sessions = user_scoped_query(Session, user).with_only_columns(Session.id)
        await db.execute(
            delete(Message).where(
                Message.session_id == session.id, Message.session_id.in_(owned_sessions)
            )
        )
        session.message_count = 0
        session.last_message_at = None
    return session


async def archive(db, user, sid, registry):
    async with edit_session(db, user, sid, registry) as session:
        registry.abort_session(session.id, user.id)
        session.is_archived = True

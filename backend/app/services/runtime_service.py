import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field, replace
from time import monotonic
from uuid import uuid4
from weakref import WeakValueDictionary

from sqlalchemy import update
from tuagent.agent import Agent
from tuagent.loop import _can_continue
from tuagent.messages import RunResult, UserMessage
from tuagent.trace import TraceRecorder, compose_event_handlers

from app.core.config import ModelPrice
from app.core.errors import AppError, not_found, unauthorized
from app.core.logging import context
from app.core.security import utc_now
from app.models.tables import DiagnosisRecord, Message, RunTrace, Session, User
from app.services import session_service
from app.services.agent_factory import RunOptions
from app.services.diagnosis_service import accepted_record
from app.services.ownership import require_owner, user_scoped_query
from app.services.permission_service import (
    get_access_policy,
    record_tool_sources,
    require_history_access,
    require_recorded_access,
    run_access_stamp,
    trace_access_stamp,
)
from app.services.quota_service import check_admission
from app.services.rate_limit import RateLimiterBackend
from app.services.run_events import RunEvents, token_usage

logger = logging.getLogger(__name__)


@dataclass
class ActiveRun:
    id: str
    session_id: str
    user: User
    agent: Agent
    events: RunEvents
    previous_count: int
    price: ModelPrice | None = None
    metric_model: str = "other"
    persisted_count: int = field(init=False)
    task: asyncio.Task | None = None
    abort_requested: bool = False
    started: float = field(default_factory=monotonic)

    def __post_init__(self):
        self.persisted_count = self.previous_count

    def abort(self):
        self.abort_requested = True
        self.agent.abort()


class ActiveRunRegistry:
    """Lives on one ASGI event loop. Guards cover only short database operations."""

    def __init__(self):
        self.by_session = {}
        self.by_id = {}
        self._guards = WeakValueDictionary()
        self.worker_id = str(uuid4())
        self._recovery_lock = asyncio.Lock()
        self.reconciled = False

    async def recover(self, sessions):
        if not self.reconciled:
            async with self._recovery_lock:
                if not self.reconciled:
                    await reconcile_orphaned_runs(sessions)
                    self.reconciled = True

    def guard(self, sid):
        return self._guards.setdefault(sid, asyncio.Lock())

    def require_idle(self, sid):
        if sid in self.by_session:
            raise AppError(409, "SESSION_BUSY", "会话已有运行中的诊断任务")

    def add(self, run):
        self.by_session[run.session_id] = self.by_id[run.id] = run

    def release(self, run):
        del self.by_session[run.session_id], self.by_id[run.id]

    def abort_session(self, sid, uid):
        run = self.by_session.get(sid)
        if run is not None and run.user.id == uid:
            run.abort()

    async def shutdown(self):
        runs = list(self.by_id.values())
        for run in runs:
            run.abort()
        await asyncio.gather(*(run.task for run in runs))


async def reconcile_orphaned_runs(sessions):
    """Single-worker startup maintenance, before this worker admits any runs."""
    async with sessions.begin() as db:
        await db.execute(
            update(RunTrace)
            .where(RunTrace.status == "running")
            .values(
                status="failed", error_code="process_interrupted", finished_at=utc_now()
            )
        )


def request_fingerprint(request):
    payload = {"operation": "continue" if request is None else "run"}
    if request is not None:
        payload.update(request.model_dump(mode="json", exclude_none=True))
        payload["prompt"] = request.prompt.strip().replace("\r\n", "\n")
    canonical = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


@dataclass
class ReplayedRun:
    events: RunEvents
    task: None = None


def run_records(user, sid, rid):
    return user_scoped_query(DiagnosisRecord, user).where(
        DiagnosisRecord.session_id == sid, DiagnosisRecord.run_id == rid
    )


def trace_usage(saved):
    return {
        "input_tokens": saved.input_tokens,
        "output_tokens": saved.output_tokens,
        "total_tokens": saved.total_tokens,
    }


async def can_resume_session(db, user, sid):
    tail = await db.scalar(
        user_scoped_query(Message, user)
        .where(Message.session_id == sid)
        .with_only_columns(Message.role)
        .order_by(Message.seq_no.desc())
        .limit(1)
    )
    return tail in ("user", "tool_result")


async def replay(db, user, saved, maxsize):
    events = RunEvents(saved.run_id, maxsize)
    events.send(
        "run_start",
        session_id=saved.session_id,
        replayed=True,
        started_at=saved.started_at.isoformat(timespec="milliseconds") + "Z",
    )
    session_messages = user_scoped_query(Message, user).where(
        Message.session_id == saved.session_id
    )
    last = await db.scalar(
        session_messages.where(Message.run_id == saved.run_id)
        .order_by(Message.seq_no.desc())
        .limit(1)
    )
    replay_text = None
    if last and last.role == "assistant" and not last.tool_calls_json and last.content:
        replay_text = {"turn": saved.turns_count, "delta": last.content}
    records = await db.scalars(
        run_records(user, saved.session_id, saved.run_id).order_by(
            DiagnosisRecord.created_at, DiagnosisRecord.id
        )
    )
    archived = [(record.id, record.record_json) for record in records]
    error = None
    if saved.status == "failed":
        error = {"code": saved.error_code or "AGENT_ERROR", "message": "诊断运行失败"}
    events.finish(
        archived,
        {
            "status": saved.status,
            "error_code": saved.error_code,
            "duration_ms": saved.duration_ms,
            "can_continue": await can_resume_session(db, user, saved.session_id),
            "usage": trace_usage(saved),
        },
        error,
        replay_text=replay_text,
    )
    await db.commit()
    return ReplayedRun(events)


async def start_run(db, user, sid, request, state, idempotency_key=None):
    sid = session_service.session_key(sid)
    registry = state.runs
    await registry.recover(state.sessions)
    async with registry.guard(sid):
        await db.commit()
        session = await session_service.active_session(db, user, sid)
        ctx = context.get()
        if ctx:
            ctx.session_id = sid
        await db.refresh(user)
        if not user.is_active:
            raise unauthorized()
        policy = await get_access_policy(db, user)
        options = RunOptions.resolve(
            session, request, state.settings, policy=policy, sessions=state.sessions
        )
        await require_history_access(db, user, sid, policy)
        fingerprint = None
        if idempotency_key is not None:
            if not re.fullmatch(r"[!-~]{1,128}", idempotency_key):
                raise AppError(
                    400,
                    "VALIDATION_ERROR",
                    "Idempotency-Key 需为 1 至 128 个可见 ASCII 字符",
                )
            fingerprint = request_fingerprint(request)
            saved = await db.scalar(
                user_scoped_query(RunTrace, user).where(
                    RunTrace.session_id == sid,
                    RunTrace.idempotency_key == idempotency_key,
                )
            )
            if saved:
                if saved.request_fingerprint != fingerprint:
                    raise AppError(
                        409, "IDEMPOTENCY_CONFLICT", "该幂等键已用于其他请求"
                    )
                if saved.status == "running":
                    raise AppError(
                        409,
                        "SESSION_BUSY",
                        "原诊断任务正在运行",
                        details={"run_id": saved.run_id},
                    )
                if ctx:
                    ctx.run_id = saved.run_id
                require_recorded_access(policy, trace_access_stamp(saved), raw=True)
                return await replay(db, user, saved, state.settings.sse_queue_maxsize)
        registry.require_idle(sid)
        user_limit = await check_admission(db, user, state.settings, options.model_name)
        rid = str(uuid4())
        limiter: RateLimiterBackend = state.rate_limiter
        await limiter.acquire(user.id, rid, user_limit)
        try:
            history = session_service.db_messages_to_tuagent(
                await session_service.history(db, user, sid)
            )
            if request is None and not _can_continue(history):
                raise AppError(400, "VALIDATION_ERROR", "当前会话历史无法续跑")
            agent = state.agent_factory(options, history)
            run = ActiveRun(
                rid,
                sid,
                user,
                agent,
                RunEvents(rid, state.settings.sse_queue_maxsize),
                len(history),
                state.settings.model_pricing_json.get(options.model_name),
                metric_model=options.model_name
                if options.model_name
                in (
                    state.settings.llm_default_model,
                    *state.settings.model_pricing_json,
                )
                else "other",
            )
            await create_run_trace(
                db, run, options, idempotency_key, fingerprint, registry
            )
        except BaseException:
            await limiter.release(rid, started=False)
            raise
        if ctx:
            ctx.run_id = rid
        registry.add(run)
        run.task = asyncio.create_task(
            execute(run, request, state), name=f"diagnosis-{rid}"
        )
        return run


async def create_run_trace(db, run, options, idempotency_key, fingerprint, registry):
    now = utc_now()
    ctx = context.get()
    db.add(
        RunTrace(
            run_id=run.id,
            user_id=run.user.id,
            session_id=run.session_id,
            started_at=now,
            model_name=options.model_name,
            status="running",
            spans_json={
                "access_scope": run_access_stamp(options.policy, options.source)
            },
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            heartbeat_at=now,
            worker_id=registry.worker_id,
            request_id=ctx.request_id if ctx else None,
            trace_id=ctx.trace_id if ctx else None,
        )
    )
    await db.commit()
    run.events.send(
        "run_start",
        session_id=run.session_id,
        started_at=now.isoformat(timespec="milliseconds") + "Z",
    )


async def abort_run(db, user, rid, registry):
    await require_owner(db, RunTrace, rid, user)
    run = registry.by_id.get(rid.lower())
    if run is None or run.user.id != user.id:
        raise not_found()
    run.abort()
    return {"run_id": rid, "status": "aborting"}


async def persist_progress(db, run, messages, end, turns, usage):
    session = await require_owner(db, Session, run.session_id, run.user)
    saved = await require_owner(db, RunTrace, run.id, run.user)
    # The session guard excludes reset and concurrent runs. The durable cursor also
    # handles a retry after a commit whose acknowledgement was lost.
    start = session.message_count
    if (
        end - len(messages) != run.persisted_count
        or not run.persisted_count <= start <= end
    ):
        raise RuntimeError("Inconsistent session checkpoint cursor")
    messages = messages[start - run.persisted_count :]
    rows = session_service.tuagent_messages_to_db(
        messages, session.id, run.id, start + 1
    )
    db.add_all(rows)
    if (
        rows
        and isinstance(saved.spans_json, dict)
        and "access_scope" in saved.spans_json
    ):
        saved.spans_json = {
            **saved.spans_json,
            "access_scope": record_tool_sources(saved.spans_json["access_scope"], rows),
        }
    now = utc_now()
    if rows:
        session.last_message_at = now
        session.message_count = end
        if (
            not start
            and session.title == "新诊断会话"
            and isinstance(messages[0], UserMessage)
        ):
            session.title = messages[0].content.strip()[:30] or session.title

    records = [
        record for row in rows if (record := accepted_record(row, session, run.id))
    ]
    if records:
        existing = set(
            await db.scalars(
                run_records(run.user, session.id, run.id).with_only_columns(
                    DiagnosisRecord.source_tool_call_id
                )
            )
        )
        for record in records:
            if record.source_tool_call_id not in existing:
                db.add(record)
                existing.add(record.source_tool_call_id)

    # An exceptional SDK exit may lack final usage. Keep every committed token.
    session.total_tokens += max(0, usage["total_tokens"] - saved.total_tokens)
    saved.input_tokens = max(usage["input_tokens"], saved.input_tokens)
    saved.output_tokens = max(usage["output_tokens"], saved.output_tokens)
    saved.total_tokens = max(usage["total_tokens"], saved.total_tokens)
    if run.price is not None:
        saved.estimated_cost_usd = run.price.estimate(
            saved.input_tokens, saved.output_tokens
        )
    saved.turns_count = max(turns, saved.turns_count)
    saved.tool_calls_count += sum(len(row.tool_calls_json or ()) for row in rows)
    saved.heartbeat_at = now
    return saved


async def settle(run, result, trace, duration_ms, usage, sessions):
    history = run.agent.history
    end = len(history)
    async with sessions.begin() as db:
        saved = await persist_progress(
            db, run, history[run.persisted_count :], end, result.turns, usage
        )
        saved.status, saved.error_code = result.status, result.error_code
        saved.finished_at, saved.duration_ms = saved.heartbeat_at, duration_ms
        saved.spans_json = {**(saved.spans_json or {}), **trace}
        records = await db.scalars(
            run_records(run.user, run.session_id, run.id).order_by(
                DiagnosisRecord.created_at, DiagnosisRecord.id
            )
        )
        archived = [(r.id, r.record_json) for r in records]
        final_usage = trace_usage(saved)
    run.persisted_count = end
    return archived, final_usage


async def execute(run, request, state):
    recorder = TraceRecorder()
    observe = compose_event_handlers(recorder, run.events.observe)

    def on_event(event):
        observe(replace(event, run_id=run.id))
        if event.kind == "run_start" and run.abort_requested:
            run.agent.abort()

    async def checkpoint(point):
        async with state.runs.guard(run.session_id):
            async with state.sessions.begin() as db:
                saved = await persist_progress(
                    db,
                    run,
                    point.committed_messages,
                    point.total_history_len,
                    point.turn,
                    token_usage(point.cumulative_usage),
                )
                saved.last_checkpoint_at = saved.heartbeat_at
            run.persisted_count = point.total_history_len

    trace = {}
    usage = token_usage(None)
    status, error_code = "failed", "persistence_error"
    try:
        try:
            hooks = {"on_event": on_event, "on_checkpoint": checkpoint}
            observer = state.flight_recorder.observer(run.user.id, run.id)
            if observer is not None:
                hooks["on_model_exchange"] = observer
            if request is None:
                result = await run.agent.continue_run(**hooks)
            else:
                result = await run.agent.run(request.prompt, **hooks)
        except Exception as exc:  # noqa: BLE001 -- providers can raise arbitrary exceptions.
            logger.error("Agent failed in run %s (%s)", run.id, type(exc).__name__)
            result = RunResult("failed", (), 0, error_code="agent_error")
        snapshots = recorder.runs()
        trace = snapshots[-1] if snapshots else {}
        duration = trace.get("duration_ms", (monotonic() - run.started) * 1000)
        usage = token_usage(result.usage)
        async with state.runs.guard(run.session_id):
            records, usage = await settle(
                run, result, trace, duration, usage, state.sessions
            )
        status, error_code = result.status, result.error_code
        error = None
        if result.status == "failed":
            error = {
                "code": result.error_code or "AGENT_ERROR",
                "message": "诊断运行失败",
            }
        run.events.finish(
            records,
            {
                "status": result.status,
                "error_code": result.error_code,
                "duration_ms": duration,
                "usage": usage,
                "can_continue": _can_continue(run.agent.history),
            },
            error,
        )
    except Exception as exc:  # noqa: BLE001 -- terminate the stream even on serialization errors.
        logger.error("Could not settle run %s (%s)", run.id, type(exc).__name__)
        status, error_code = "failed", "persistence_error"
        usage = token_usage(None)
        can_continue = False
        try:
            async with state.sessions.begin() as db:
                saved = await require_owner(db, RunTrace, run.id, run.user)
                saved.status, saved.error_code, saved.finished_at = (
                    "failed",
                    "persistence_error",
                    utc_now(),
                )
                usage = trace_usage(saved)
                can_continue = await can_resume_session(db, run.user, run.session_id)
        finally:
            run.events.finish(
                [],
                {
                    "status": "failed",
                    "error_code": "persistence_error",
                    "duration_ms": (monotonic() - run.started) * 1000,
                    "usage": usage,
                    "can_continue": can_continue,
                },
                {"code": "PERSISTENCE_ERROR", "message": "诊断运行结算失败"},
            )
    finally:
        state.runs.release(run)
        await state.rate_limiter.release(run.id)
        state.metrics.finished(run, status, error_code, usage, trace)
        logger.info(
            "run_finished",
            extra={
                "event": "run_finished",
                "error_code": error_code,
                "duration_ms": (monotonic() - run.started) * 1000,
            },
        )

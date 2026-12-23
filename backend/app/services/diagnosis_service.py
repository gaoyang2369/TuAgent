from sqlalchemy import func, or_
from sqlalchemy.orm import defer

from app.models.tables import DiagnosisRecord, RunTrace
from app.schemas.conversations import TraceDetail
from app.services.ownership import require_owner, user_scoped_query
from app.services.permission_service import (
    get_access_policy,
    require_capability,
    require_source_access,
    trace_access_stamp,
)
from app.services.session_service import paginate


def accepted_record(row, session, run_id):
    if row.tool_name != "submit_diagnosis_record" or row.is_error:
        return None
    receipt = row.details_json
    if not isinstance(receipt, dict) or receipt.get("status") != "accepted":
        return None
    data = receipt["record"]
    code = next(
        (
            claim["code"]
            for field in ("events", "manual_causes")
            for claim in data.get(field, [])[:1]
            if claim.get("code")
        ),
        None,
    )
    # Bounded search columns are projections. Keep the full verified record and report.
    return DiagnosisRecord(
        session_id=session.id,
        user_id=session.user_id,
        run_id=run_id,
        source_tool_call_id=row.tool_call_id,
        subject_type=data["subject_type"],
        title=data["title"][:200],
        summary=data["summary"],
        table_name=data["table_name"][:64],
        profile_version=data["profile_version"][:64],
        requested_range_beijing=data["requested_range_beijing"][:128],
        coverage_summary=data["coverage_summary"][:255],
        primary_code=code[:16] if code else None,
        record_json=data,
        markdown_report=receipt["markdown"],
    )


async def diagnoses(db, user, page, size, table_name, primary_code, subject_type, q):
    policy = await get_access_policy(db, user)
    require_capability(policy, "diagnosis:read_own")
    query = user_scoped_query(DiagnosisRecord, user).where(
        DiagnosisRecord.table_name.in_(policy.allowed_sources)
    )
    for column, value in (
        (DiagnosisRecord.table_name, table_name),
        (DiagnosisRecord.primary_code, primary_code),
        (DiagnosisRecord.subject_type, subject_type),
    ):
        if value is not None:
            query = query.where(column == value)
    if q:
        query = query.where(
            or_(
                DiagnosisRecord.title.icontains(q, autoescape=True),
                DiagnosisRecord.summary.icontains(q, autoescape=True),
            )
        )
    query = query.options(
        defer(DiagnosisRecord.record_json), defer(DiagnosisRecord.markdown_report)
    )
    return await paginate(
        db,
        query.order_by(DiagnosisRecord.created_at.desc(), DiagnosisRecord.id),
        page,
        size,
    )


async def get_record(db, user, rid):
    policy = await get_access_policy(db, user)
    require_capability(policy, "diagnosis:read_own")
    record = await require_owner(db, DiagnosisRecord, rid, user)
    require_source_access(policy, record.table_name)
    return record


async def delete_record(db, user, rid):
    record = await get_record(db, user, rid)
    await db.delete(record)
    await db.commit()


async def trace_detail(db, user, run_id):
    trace = await require_owner(db, RunTrace, run_id, user)
    result = TraceDetail.model_validate(trace)
    stamp = trace_access_stamp(trace)
    if stamp is None:
        return result
    policy = await get_access_policy(db, user)
    # Only change the response. Replay still needs the original access scope.
    spans = dict(trace.spans_json)
    if stamp["privileged"] and "agent:diagnose" not in policy.capabilities:
        del spans["access_scope"]
    else:
        spans["access_scope"] = {
            **stamp,
            "allowed": sorted(policy.allowed_sources.intersection(stamp["allowed"])),
            "used": sorted(policy.allowed_sources.intersection(stamp["used"])),
        }
    result.spans_json = spans
    return result


async def traces(db, user, page, size, session_id=None):
    query = user_scoped_query(RunTrace, user)
    if session_id is not None:
        query = query.where(RunTrace.session_id == session_id)
    sums = query.with_only_columns(
        *(
            func.coalesce(func.sum(column), 0).label(column.key)
            for column in (
                RunTrace.input_tokens,
                RunTrace.output_tokens,
                RunTrace.total_tokens,
            )
        )
    )
    usage = (await db.execute(sums)).mappings().one()
    query = query.options(defer(RunTrace.spans_json)).order_by(
        RunTrace.started_at.desc(), RunTrace.run_id
    )
    return {**await paginate(db, query, page, size), "usage": dict(usage)}

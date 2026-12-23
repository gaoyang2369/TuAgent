from dataclasses import dataclass

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tuagent.telemetry.contracts import TableName

from app.core.errors import AppError
from app.models.tables import Message, RunTrace, User, UserDeviceAssignment
from app.schemas.users import Role
from app.services.device_registry import DEVICES
from app.services.ownership import user_scoped_query

ALL_DEVICES = frozenset(device.table_name for device in DEVICES)
READ = frozenset({"telemetry:read", "manual:read_global", "agent:query_stats"})
ENGINEERING = READ | {
    "manual:manage_private",
    "agent:diagnose",
    "agent:operational_report",
    "diagnosis:read_own",
}
CAPABILITIES = {
    "guest": READ,
    "engineer": ENGINEERING,
    "admin": ENGINEERING | {"admin:manage", "manual:manage_global"},
}


@dataclass(frozen=True)
class AccessPolicy:
    user_id: str
    role: Role
    allowed_sources: frozenset[TableName]
    capabilities: frozenset[str]


async def get_access_policy(db: AsyncSession, user: User) -> AccessPolicy:
    sources = ALL_DEVICES
    if user.role == "engineer":
        assigned = await db.scalars(
            select(UserDeviceAssignment.table_name).where(
                UserDeviceAssignment.user_id == user.id
            )
        )
        sources = ALL_DEVICES.intersection(assigned)
    return AccessPolicy(user.id, user.role, sources, CAPABILITIES[user.role])


def require_capability(policy, capability):
    if capability not in policy.capabilities:
        raise AppError(403, "FORBIDDEN", "当前账号无此权限")


def require_source_access(policy, table_name):
    if table_name not in policy.allowed_sources:
        message = (
            "当前账号无权访问该设备"
            if policy.allowed_sources
            else "尚未分配负责设备，请联系管理员"
        )
        raise AppError(403, "FORBIDDEN", message)


def manual_scope_for(policy, requested, default):
    if "manual:manage_private" not in policy.capabilities:
        if requested == "private":
            raise AppError(403, "FORBIDDEN", "游客仅可读取全局手册")
        return "global"
    return requested or default


def run_access_stamp(policy, source):
    return {
        "allowed": sorted(policy.allowed_sources),
        "used": [source] if source else [],
        "privileged": "agent:diagnose" in policy.capabilities,
    }


def record_tool_sources(stamp, rows):
    used = set(stamp["used"])
    for row in rows:
        if (
            row.role != "tool_result"
            or row.is_error
            or not isinstance(row.details_json, dict)
        ):
            continue
        result = row.details_json
        for key in ("source", "record"):
            source = result.get(key)
            if isinstance(source, dict) and source.get("table_name"):
                used.add(source["table_name"])
        if row.tool_name == "search_diagnosis_history":
            names = {item["device_name"] for item in result.get("records", [])}
            used.update(d.table_name for d in DEVICES if d.display_name in names)
    return {**stamp, "used": sorted(used)}


def trace_access_stamp(trace):
    return (
        trace.spans_json.get("access_scope")
        if isinstance(trace.spans_json, dict)
        else None
    )


def require_recorded_access(policy, stamp, *, raw=False):
    # Legacy runs predate device isolation and could read every device and private manuals.
    if stamp is None or stamp["privileged"]:
        require_capability(policy, "agent:diagnose")
    sources = ALL_DEVICES if stamp is None else stamp["allowed" if raw else "used"]
    for source in sources:
        require_source_access(policy, source)


async def require_history_access(db, user, sid, policy):
    if (
        policy.allowed_sources == ALL_DEVICES
        and "agent:diagnose" in policy.capabilities
    ):
        return
    # A model turn and its answer can draw on every preceding turn. Check all
    # retained runs, including those that selected devices only through tools.
    runs = (
        user_scoped_query(Message, user)
        .where(Message.session_id == sid)
        .with_only_columns(Message.run_id)
        .distinct()
        .subquery()
    )
    # Treat missing traces like pre-isolation rows, including null run IDs.
    query = (
        select(RunTrace.spans_json["access_scope"])
        .select_from(runs)
        .outerjoin(
            RunTrace,
            and_(
                RunTrace.run_id == runs.c.run_id,
                RunTrace.session_id == sid,
                RunTrace.user_id == user.id,
            ),
        )
    )
    for stamp in await db.scalars(query):
        require_recorded_access(policy, stamp)

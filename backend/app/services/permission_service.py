from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tuagent.telemetry.contracts import TableName

from app.core.errors import AppError
from app.models.tables import User, UserDeviceAssignment
from app.schemas.users import Role
from app.services.device_registry import DEVICES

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

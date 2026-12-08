from datetime import datetime, time, timedelta

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.deps import require_admin
from app.core.errors import AppError, not_found
from app.core.security import utc_now
from app.models.tables import (
    DiagnosisRecord,
    Manual,
    RunTrace,
    Session,
    User,
    UserDeviceAssignment,
)
from app.schemas.users import (
    ManagedUser,
    Profile,
    PublicUser,
    UpdateUser,
    UserPage,
    UserStats,
)

from .ownership import user_scoped_query
from .permission_service import ALL_DEVICES, get_access_policy, require_capability
from .quota_service import list_user_quotas, quota_defaults


async def overview(db: AsyncSession):
    models = {
        "user_count": User,
        "session_count": Session,
        "diagnosis_count": DiagnosisRecord,
        "manual_count": Manual,
    }
    counts = await db.execute(
        select(
            *(
                select(func.count()).select_from(model).scalar_subquery().label(key)
                for key, model in models.items()
            )
        )
    )
    now = utc_now()
    first = now.date() - timedelta(days=6)
    day = func.date(RunTrace.started_at)
    rows = await db.execute(
        select(
            day,
            func.count(),
            func.sum(RunTrace.total_tokens),
            func.avg(case((RunTrace.finished_at.is_not(None), RunTrace.duration_ms))),
        )
        .where(RunTrace.started_at.between(datetime.combine(first, time.min), now))
        .group_by(day)
    )
    daily = {str(date): (runs, int(tokens), avg) for date, runs, tokens, avg in rows}
    trend = []
    for offset in range(7):
        date = (first + timedelta(days=offset)).isoformat()
        runs, tokens, avg = daily.get(date, (0, 0, None))
        trend.append(
            {
                "date": date,
                "run_count": runs,
                "total_tokens": tokens,
                "avg_duration_ms": avg,
            }
        )
    return {
        **counts.mappings().one(),
        "last_7_days": {
            "run_count": sum(row["run_count"] for row in trend),
            "total_tokens": sum(row["total_tokens"] for row in trend),
            "daily": trend,
        },
    }


async def profile(db: AsyncSession, user: User) -> Profile:
    def count(model, *conditions):
        return (
            user_scoped_query(model, user)
            .where(*conditions)
            .with_only_columns(func.count(model.id))
            .scalar_subquery()
        )

    policy = await get_access_policy(db, user)
    counts = await db.execute(
        select(
            count(Session, Session.is_archived.is_(False)).label("session_count"),
            count(
                DiagnosisRecord,
                DiagnosisRecord.table_name.in_(policy.allowed_sources),
                "diagnosis:read_own" in policy.capabilities,
            ).label("diagnosis_record_count"),
            count(
                Manual,
                Manual.scope == "private",
                "manual:manage_private" in policy.capabilities,
            ).label("private_manual_count"),
        )
    )
    return Profile(
        **PublicUser.model_validate(user).model_dump(),
        permissions=sorted(policy.capabilities),
        allowed_sources=sorted(policy.allowed_sources),
        assigned_devices=sorted(policy.allowed_sources)
        if user.role == "engineer"
        else [],
        stats=UserStats(**counts.mappings().one()),
    )


async def list_users(
    db: AsyncSession, admin: User, page: int, page_size: int, q: str, settings: Settings
) -> UserPage:
    require_admin(admin)
    stmt = select(User)
    if q:
        stmt = stmt.where(
            or_(
                *(
                    column.icontains(q, autoescape=True)
                    for column in (User.username, User.email, User.display_name)
                )
            )
        )
    total = await db.scalar(stmt.with_only_columns(func.count(User.id)))
    rows = await db.scalars(
        stmt.order_by(User.username, User.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    users = rows.all()
    assignments = {user.id: [] for user in users}
    for uid, source in await db.execute(
        select(UserDeviceAssignment.user_id, UserDeviceAssignment.table_name)
        .where(UserDeviceAssignment.user_id.in_(assignments))
        .order_by(UserDeviceAssignment.table_name)
    ):
        assignments[uid].append(source)
    defaults = quota_defaults(settings)
    quotas = await list_user_quotas(db, list(assignments), defaults)
    items = [
        ManagedUser(
            **PublicUser.model_validate(user).model_dump(),
            assigned_devices=assignments[user.id],
            quota=quotas[user.id],
        )
        for user in users
    ]
    return UserPage(
        items=items, total=total, page=page, page_size=page_size, quota_defaults=defaults
    )


async def update_user(
    db: AsyncSession, admin: User, user_id: str, changes: UpdateUser
) -> User:
    target = await db.get(User, user_id)
    if target is None:
        raise not_found()
    if target.id == admin.id and (
        (changes.role is not None and changes.role != "admin")
        or changes.is_active is False
    ):
        raise AppError(403, "FORBIDDEN", "管理员不能禁用自己或降低自己的角色")
    for field, value in changes.model_dump(exclude_unset=True).items():
        setattr(target, field, value)
    await db.commit()
    await db.refresh(target)
    return target


async def assign_devices(db, admin, user_id, table_names):
    require_capability(await get_access_policy(db, admin), "admin:manage")
    wanted = set(table_names)
    if not wanted <= ALL_DEVICES:
        raise AppError(400, "VALIDATION_ERROR", "设备编号无效")
    target = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if target is None:
        raise not_found()
    assignment = UserDeviceAssignment
    existing = set(
        await db.scalars(
            select(assignment.table_name)
            .where(assignment.user_id == user_id)
            .with_for_update()
        )
    )
    await db.execute(
        delete(assignment).where(
            assignment.user_id == user_id, assignment.table_name.in_(existing - wanted)
        )
    )
    db.add_all(
        [
            assignment(user_id=user_id, table_name=source, assigned_by=admin.id)
            for source in wanted - existing
        ]
    )
    await db.commit()
    return {"user_id": user_id, "assigned_devices": sorted(wanted)}

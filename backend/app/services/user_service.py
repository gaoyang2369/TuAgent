from datetime import datetime, time, timedelta

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, not_found
from app.core.security import utc_now
from app.models.tables import DiagnosisRecord, Manual, RunTrace, Session, User
from app.schemas.users import Profile, PublicUser, UpdateUser, UserPage, UserStats

from .ownership import user_scoped_query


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

    counts = await db.execute(
        select(
            count(Session, Session.is_archived.is_(False)).label("session_count"),
            count(DiagnosisRecord).label("diagnosis_record_count"),
            count(Manual, Manual.scope == "private").label("private_manual_count"),
        )
    )
    return Profile(
        **PublicUser.model_validate(user).model_dump(),
        stats=UserStats(**counts.mappings().one()),
    )


async def list_users(db: AsyncSession, page: int, page_size: int, q: str) -> UserPage:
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
    return UserPage(items=rows.all(), total=total, page=page, page_size=page_size)


async def update_user(
    db: AsyncSession, admin: User, user_id: str, changes: UpdateUser
) -> User:
    target = await db.get(User, user_id)
    if target is None:
        raise not_found()
    if target.id == admin.id and (
        changes.role == "engineer" or changes.is_active is False
    ):
        raise AppError(403, "FORBIDDEN", "管理员不能禁用自己或降低自己的角色")
    for field, value in changes.model_dump(exclude_unset=True).items():
        setattr(target, field, value)
    await db.commit()
    await db.refresh(target)
    return target

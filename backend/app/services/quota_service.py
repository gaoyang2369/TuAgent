"""UTC-day admission and accounting on the application database."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import case, func, select
from sqlalchemy.dialects import mysql, sqlite

from app.core.deps import require_admin
from app.core.errors import AppError, not_found
from app.core.security import utc_now
from app.models.tables import RunTrace, User, UserQuota
from app.schemas.users import QuotaDefaults


class QuotaPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    daily_token_limit: int | None = Field(default=None, ge=0, le=2**63 - 1, strict=True)
    daily_cost_limit_usd: Decimal | None = Field(
        default=None, ge=0, max_digits=10, decimal_places=4
    )
    max_concurrent_runs: int | None = Field(default=None, ge=1, le=255, strict=True)

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("Supply at least one quota field")
        return self


def _day_filter(day: date):
    start = datetime.combine(day, time.min)
    if day == date.max:
        return (RunTrace.started_at >= start,)
    return RunTrace.started_at >= start, RunTrace.started_at < start + timedelta(days=1)


def quota_defaults(settings):
    return QuotaDefaults(
        daily_token_limit=settings.default_user_daily_tokens,
        daily_cost_limit_usd=settings.default_user_daily_cost_usd,
        max_concurrent_runs=settings.max_user_concurrent_runs,
    )


async def list_user_quotas(db, user_ids, defaults: QuotaDefaults):
    if not user_ids:
        return {}
    day = utc_now().date()
    rows = await db.scalars(select(UserQuota).where(UserQuota.user_id.in_(user_ids)))
    quotas = {row.user_id: row for row in rows}
    usage = await db.execute(
        select(
            RunTrace.user_id,
            func.coalesce(func.sum(RunTrace.total_tokens), 0),
            func.coalesce(func.sum(RunTrace.estimated_cost_usd), 0),
        )
        .where(RunTrace.user_id.in_(user_ids), *_day_filter(day))
        .group_by(RunTrace.user_id)
    )
    totals = {uid: (int(tokens), cost) for uid, tokens, cost in usage}
    result = {}
    for uid in user_ids:
        overrides = {name: getattr(quotas.get(uid), name, None) for name, _ in defaults}
        custom = {name: value for name, value in overrides.items() if value is not None}
        limits = defaults.model_dump() | custom
        used_tokens, used_cost = totals.get(uid, (0, Decimal(0)))
        tokens, cost = limits["daily_token_limit"], limits["daily_cost_limit_usd"]
        result[uid] = {
            **limits,
            "day": day,
            "used_tokens": used_tokens,
            "estimated_cost_usd": used_cost,
            "remaining_tokens": max(0, tokens - used_tokens) if tokens else None,
            "remaining_cost_usd": max(0, cost - used_cost) if cost else None,
            "is_custom": bool(custom),
            "overrides": overrides,
        }
    return result


async def current_quota(db, user, settings):
    quotas = await list_user_quotas(db, [user.id], quota_defaults(settings))
    return quotas[user.id]


async def check_admission(db, user, settings, model_name):
    quota = await current_quota(db, user, settings)
    if quota["remaining_tokens"] == 0 or quota["remaining_cost_usd"] == 0:
        raise AppError(429, "QUOTA_EXCEEDED", "今日诊断配额已用尽")
    if quota["daily_cost_limit_usd"] and model_name not in settings.model_pricing_json:
        raise AppError(503, "MODEL_PRICE_UNAVAILABLE", "该模型尚未配置费用单价")
    return quota["max_concurrent_runs"]


async def update_quota(db, admin, user_id, changes, settings):
    require_admin(admin)
    user = await db.get(User, user_id)
    if user is None:
        raise not_found()
    # Concurrent partial PATCHes must preserve every unspecified field.
    values = {**changes.model_dump(exclude_unset=True), "updated_at": utc_now()}
    if db.get_bind().dialect.name == "mysql":
        query = mysql.insert(UserQuota).values(user_id=user_id, **values)
        query = query.on_duplicate_key_update(**values)
    else:
        query = sqlite.insert(UserQuota).values(user_id=user_id, **values)
        query = query.on_conflict_do_update(index_elements=["user_id"], set_=values)
    await db.execute(query)
    await db.commit()
    return await current_quota(db, user, settings)


async def usage_summary(db, admin, day):
    require_admin(admin)
    day = day or utc_now().date()
    query = (
        select(
            RunTrace.user_id,
            RunTrace.model_name,
            func.coalesce(User.username, "").label("username"),
            func.coalesce(User.display_name, "").label("display_name"),
            func.count().label("runs"),
            func.sum(case((RunTrace.status == "failed", 1), else_=0)).label(
                "failed_runs"
            ),
            func.sum(RunTrace.input_tokens).label("input_tokens"),
            func.sum(RunTrace.output_tokens).label("output_tokens"),
            func.sum(RunTrace.total_tokens).label("total_tokens"),
            func.sum(RunTrace.estimated_cost_usd).label("estimated_cost_usd"),
        )
        .outerjoin(User, User.id == RunTrace.user_id)
        .where(*_day_filter(day))
        .group_by(
            RunTrace.user_id, RunTrace.model_name, User.username, User.display_name
        )
        .order_by(RunTrace.user_id, RunTrace.model_name)
    )
    rows = (await db.execute(query)).mappings()
    return {
        "day": day,
        "items": [
            {**row, "error_rate": row["failed_runs"] / row["runs"]} for row in rows
        ],
    }

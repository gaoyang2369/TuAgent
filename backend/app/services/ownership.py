from typing import TypeVar

from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import not_found
from app.models.tables import (
    DiagnosisRecord,
    Manual,
    ManualJob,
    Message,
    RunTrace,
    Session,
    User,
)

Resource = TypeVar(
    "Resource", Session, DiagnosisRecord, RunTrace, Manual, ManualJob, Message
)


def user_scoped_query(model: type[Resource], user: User):
    """Private ownership only. Messages inherit ownership through their session."""
    stmt = select(model)
    if model is Message:
        return stmt.join(Session, Message.session_id == Session.id).where(
            Session.user_id == user.id
        )
    if model is Manual:
        return stmt.where(Manual.owner_id == user.id)
    return stmt.where(model.user_id == user.id)


async def require_owner(
    db: AsyncSession, model: type[Resource], resource_id: str | int, user: User
) -> Resource:
    (key,) = inspect(model).primary_key
    resource = await db.scalar(user_scoped_query(model, user).where(key == resource_id))
    if resource is None:
        raise not_found()
    return resource

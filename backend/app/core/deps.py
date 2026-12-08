from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.tables import User
from app.services.permission_service import (
    CAPABILITIES,
    AccessPolicy,
    get_access_policy,
)

from .config import Settings
from .errors import AppError, unauthorized
from .logging import context
from .security import access_subject


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessions() as db:
        yield db


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


Db = Annotated[AsyncSession, Depends(get_db)]
Config = Annotated[Settings, Depends(get_settings)]
bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    db: Db,
    settings: Config,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if auth is None:
        raise unauthorized()
    user = await db.get(User, access_subject(auth.credentials, settings))
    if user is None or not user.is_active:
        raise unauthorized()
    if ctx := context.get():
        ctx.user_id = user.id
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def current_policy(db: Db, user: CurrentUser):
    return await get_access_policy(db, user)


Policy = Annotated[AccessPolicy, Depends(current_policy)]


def require_admin(user: CurrentUser) -> User:
    if "admin:manage" not in CAPABILITIES[user.role]:
        raise AppError(403, "FORBIDDEN", "需要管理员权限")
    return user


Admin = Annotated[User, Depends(require_admin)]

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from app.core.deps import Admin, Config, CurrentUser, Db
from app.schemas.users import (
    DeviceAssignment,
    Profile,
    PublicUser,
    UpdateUser,
    UserPage,
)
from app.services import quota_service, user_service

router = APIRouter(tags=["users"])


@router.get("/users/me/quota")
async def my_quota(db: Db, user: CurrentUser, settings: Config):
    return await quota_service.current_quota(db, user, settings)


@router.get("/admin/usage/summary")
async def usage_summary(db: Db, admin: Admin, day: date | None = None):
    return await quota_service.usage_summary(db, admin, day)


@router.patch("/admin/users/{user_id}/quota")
async def update_quota(
    user_id: str,
    changes: quota_service.QuotaPatch,
    db: Db,
    admin: Admin,
    settings: Config,
):
    return await quota_service.update_quota(db, admin, user_id, changes, settings)


@router.get("/admin/overview")
async def overview(db: Db, admin: Admin):
    return await user_service.overview(db)


@router.get("/users/me")
async def me(db: Db, user: CurrentUser) -> Profile:
    return await user_service.profile(db, user)


@router.get("/admin/users")
async def users(
    db: Db,
    admin: Admin,
    settings: Config,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str, Query(max_length=128)] = "",
) -> UserPage:
    return await user_service.list_users(db, admin, page, page_size, q.strip(), settings)


@router.patch("/admin/users/{user_id}", response_model=PublicUser)
async def update_user(user_id: str, changes: UpdateUser, db: Db, admin: Admin):
    return await user_service.update_user(db, admin, user_id, changes)


@router.put("/admin/users/{user_id}/devices")
async def assign_devices(user_id: str, data: DeviceAssignment, db: Db, admin: Admin):
    return await user_service.assign_devices(db, admin, user_id, data.table_names)

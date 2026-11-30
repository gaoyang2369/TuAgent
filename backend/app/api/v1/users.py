from typing import Annotated

from fastapi import APIRouter, Query

from app.core.deps import Admin, CurrentUser, Db
from app.schemas.users import Profile, PublicUser, UpdateUser, UserPage
from app.services import user_service

router = APIRouter(tags=["users"])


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
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str, Query(max_length=128)] = "",
) -> UserPage:
    return await user_service.list_users(db, page, page_size, q.strip())


@router.patch("/admin/users/{user_id}", response_model=PublicUser)
async def update_user(user_id: str, changes: UpdateUser, db: Db, admin: Admin):
    return await user_service.update_user(db, admin, user_id, changes)

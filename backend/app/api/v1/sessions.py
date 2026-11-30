from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.core.deps import CurrentUser, Db
from app.schemas.conversations import Page, SessionChanges, SessionDetail, SessionInfo
from app.services import session_service as service

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.get("", response_model=Page[SessionInfo])
async def sessions(
    db: Db,
    user: CurrentUser,
    q: Annotated[str, Query(max_length=160)] = "",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    return await service.sessions(db, user, q, page, page_size)


@router.post("", status_code=201, response_model=SessionInfo)
async def create(data: SessionChanges, db: Db, user: CurrentUser):
    return await service.create(db, user, data)


@router.get("/{session_id}", response_model=SessionDetail)
async def detail(session_id: str, db: Db, user: CurrentUser):
    return await service.detail(db, user, session_id)


@router.patch("/{session_id}", response_model=SessionInfo)
async def patch(
    session_id: str, data: SessionChanges, db: Db, user: CurrentUser, request: Request
):
    return await service.update(db, user, session_id, request.app.state.runs, data)


@router.delete("/{session_id}", status_code=204)
async def archive(session_id: str, db: Db, user: CurrentUser, request: Request):
    await service.archive(db, user, session_id, request.app.state.runs)
    return Response(status_code=204)


@router.post("/{session_id}/reset", response_model=SessionInfo)
async def reset(session_id: str, db: Db, user: CurrentUser, request: Request):
    return await service.reset(db, user, session_id, request.app.state.runs)

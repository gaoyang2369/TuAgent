from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from app.core.deps import CurrentUser, Db
from app.schemas.conversations import TraceDetail, TracePage
from app.services.diagnosis_service import trace_detail, traces

router = APIRouter(tags=["traces"])


@router.get("/runs/{run_id}/trace", response_model=TraceDetail)
async def trace(run_id: str, db: Db, user: CurrentUser):
    return await trace_detail(db, user, run_id)


@router.get("/runs/{run_id}/replay")
async def replay(
    run_id: str, db: Db, user: CurrentUser, request: Request, response: Response
):
    response.headers["Cache-Control"] = "no-store"
    return await request.app.state.flight_recorder.replay(db, user, run_id)


@router.get("/traces", response_model=TracePage)
async def listing(
    db: Db,
    user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    session_id: Annotated[str | None, Query(min_length=1, max_length=36)] = None,
):
    return await traces(db, user, page, page_size, session_id=session_id)

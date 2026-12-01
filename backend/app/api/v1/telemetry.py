from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import ValidationError
from tuagent.telemetry.contracts import (
    PROFILE,
    CodeField,
    EventArgs,
    SourceArgs,
    TableName,
    WindowArgs,
)

from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.services import telemetry_service as service

router = APIRouter(prefix="/telemetry", tags=["telemetry"])


def window(
    table_name: TableName,
    start_ms: int | None = None,
    end_ms: int | None = None,
    last_seconds: int | None = None,
    profile_version: str = PROFILE,
):
    if start_ms is None and end_ms is None and last_seconds is None:
        last_seconds = 3600
    try:
        return WindowArgs(
            table_name=table_name,
            start_ms=start_ms,
            end_ms=end_ms,
            last_seconds=last_seconds,
            profile_version=profile_version,
        )
    except ValidationError as exc:
        raise AppError(400, "VALIDATION_ERROR", "时间窗或字段版本无效") from exc


Window = Annotated[WindowArgs, Depends(window)]


@router.get("/overview")
async def overview(
    request: Request,
    user: CurrentUser,
    summary_window_seconds: Annotated[int, Query(ge=300, le=86400)] = 3600,
):
    return await service.read(
        service.overview, request.app.state.telemetry_source, summary_window_seconds
    )


@router.get("/sources")
async def sources(user: CurrentUser):
    return {"items": service.source_list()}


@router.get("/sources/{table_name}/metadata")
async def metadata(
    table_name: TableName,
    request: Request,
    user: CurrentUser,
    profile_version: Annotated[str, Query(min_length=1, max_length=64)] = PROFILE,
):
    return await service.read(
        service.metadata,
        request.app.state.telemetry_source,
        SourceArgs(table_name=table_name, profile_version=profile_version),
    )


@router.get("/sources/{table_name}/series")
async def series(
    request: Request,
    user: CurrentUser,
    bounds: Window,
    fields: str,
    max_points: Annotated[int, Query(ge=10, le=2000)] = 500,
):
    return await service.read(
        service.series,
        request.app.state.telemetry_source,
        bounds,
        tuple(name.strip() for name in fields.split(",")),
        max_points,
    )


@router.get("/sources/{table_name}/events")
async def events(
    request: Request,
    user: CurrentUser,
    bounds: Window,
    code_field: CodeField | Literal["all"] = "fault_code",
    target_code: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
):
    try:
        args = EventArgs(
            **bounds.model_dump(),
            code_field="fault_code" if code_field == "all" else code_field,
            target_code=target_code,
        )
    except ValidationError as exc:
        raise AppError(400, "VALIDATION_ERROR", "报码筛选条件无效") from exc
    operation = service.all_events if code_field == "all" else service.events
    return await service.read(operation, request.app.state.telemetry_source, args)


@router.get("/sources/{table_name}/health")
async def health(request: Request, user: CurrentUser, bounds: Window):
    return await service.health(request.app.state.telemetry_source, bounds)

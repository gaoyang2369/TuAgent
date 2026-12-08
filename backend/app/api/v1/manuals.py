import asyncio
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BeforeValidator, ValidationError
from starlette.responses import MalformedRangeHeader, RangeNotSatisfiable

from app.api.manual_upload import ManualUploadRoute
from app.core.deps import CurrentUser, Db
from app.core.errors import AppError, not_found
from app.models.base import new_id
from app.schemas.manuals import (
    JobInfo,
    ManualInspectResponse,
    ResolvedManualList,
    Scope,
    UploadEdition,
)
from app.services import manual_service as service
from app.services.manual_storage import pdf_path

router = APIRouter(prefix="/manuals", tags=["manuals"])
upload_router = APIRouter(route_class=ManualUploadRoute)


@router.get("")
async def manuals(
    db: Db,
    user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    scope: Scope | None = None,
    status: Literal["pending", "indexing", "ready", "failed"] | None = None,
    device_series: str | None = None,
    q: str = "",
):
    return await service.list_manuals(
        db, user, page, page_size, scope, status, device_series, q
    )


@upload_router.post("/upload", status_code=202)
async def upload(
    request: Request,
    db: Db,
    user: CurrentUser,
    file: UploadFile,
    scope: Annotated[Scope, Form()] = "private",
    document_number: Annotated[str, Form()] = "",
    edition: Annotated[str, Form()] = "",
    language: Annotated[str, Form()] = "en",
    device_series: Annotated[str, Form()] = "",
    control_units: Annotated[str, Form()] = "",
    firmware_versions: Annotated[str, Form()] = "",
    page_start: Annotated[str | None, Form()] = None,
    page_end: Annotated[str | None, Form()] = None,
    build_vectors: Annotated[bool, Form()] = True,
):
    service.authorize_write(scope, user)
    runner = request.app.state.manual_jobs
    manual_id = new_id()
    try:
        metadata = UploadEdition(
            document_number=document_number,
            edition=edition,
            language=language.strip(),
            device_series=device_series,
            control_units=control_units,
            firmware_versions=firmware_versions,
            page_start=page_start or None,
            page_end=page_end or None,
            source_url=f"{runner.settings.public_api_base_url.rstrip('/')}/api/v1/manuals/{manual_id}/file",
        )
    except ValidationError as exc:
        fields = ", ".join(
            ".".join(map(str, e["loc"])) or "page_start/page_end" for e in exc.errors()
        )
        raise AppError(
            422, "MANUAL_IMPORT_INVALID", f"手册元数据无效 ({fields})"
        ) from exc
    return await service.upload(
        db, user, runner, file, scope, metadata, build_vectors, manual_id
    )


@upload_router.post("/inspect", response_model=ManualInspectResponse)
async def inspect(request: Request, db: Db, user: CurrentUser, file: UploadFile):
    return await service.inspect(db, user, request.app.state.settings, file)


router.include_router(upload_router)


@router.get("/resolve", response_model=ResolvedManualList)
async def resolve(
    request: Request,
    db: Db,
    user: CurrentUser,
    document_number: Annotated[
        str, Query(min_length=1, max_length=128), BeforeValidator(str.strip)
    ],
    edition: Annotated[str, Query(max_length=64), BeforeValidator(str.strip)] = "",
):
    return await service.resolve(
        db, user, request.app.state.settings, document_number, edition
    )


@router.get("/baseline/{sha256}/file")
async def baseline_download(sha256: str, request: Request, user: CurrentUser):
    file = await asyncio.to_thread(
        service.get_baseline_file, request.app.state.settings, sha256
    )
    return _serve_pdf_file(request, file.path, file.file_name)


@router.get("/{manual_id}")
async def detail(manual_id: str, db: Db, user: CurrentUser):
    manual = await service.get(db, user, manual_id)
    return service.summary(
        manual, await db.scalar(service.jobs_query(manual.id).limit(1))
    )


@router.get("/{manual_id}/jobs")
async def jobs(manual_id: str, db: Db, user: CurrentUser):
    manual = await service.get(db, user, manual_id)
    rows = await db.scalars(service.jobs_query(manual.id))
    return {"items": [JobInfo.model_validate(job) for job in rows]}


@router.post("/{manual_id}/rebuild", status_code=202)
async def rebuild(
    manual_id: str,
    request: Request,
    db: Db,
    user: CurrentUser,
    build_vectors: bool = True,
):
    return await service.rebuild(
        db, user, manual_id, request.app.state.manual_jobs, build_vectors
    )


@router.get("/{manual_id}/file")
async def download(manual_id: str, request: Request, db: Db, user: CurrentUser):
    manual = await service.get(db, user, manual_id)
    path = pdf_path(request.app.state.manual_jobs.directory(manual), manual.id)
    return _serve_pdf_file(request, path, manual.file_name)


def _serve_pdf_file(request: Request, path: Path, file_name: str):
    try:
        stat = path.stat()
    except FileNotFoundError:
        raise not_found() from None
    response = FileResponse(
        path,
        stat_result=stat,
        filename=file_name,
        media_type="application/pdf",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store"},
    )
    header = request.headers.get("range")
    if header and (
        "if-range" not in request.headers
        or response._should_use_range(request.headers["if-range"])
    ):
        try:
            response._parse_range_header(header, stat.st_size)
        except MalformedRangeHeader:
            raise AppError(400, "VALIDATION_ERROR", "Range 格式无效") from None
        except RangeNotSatisfiable:
            raise HTTPException(
                416,
                "Range 超出文件长度",
                headers={"Content-Range": f"bytes */{stat.st_size}"},
            ) from None
    return response


@router.delete("/{manual_id}", status_code=204)
async def delete(manual_id: str, request: Request, db: Db, user: CurrentUser):
    await service.delete(db, user, manual_id, request.app.state.manual_jobs)
    return Response(status_code=204)

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from app.core.deps import CurrentUser, Db
from app.models.tables import DiagnosisRecord
from app.schemas.conversations import DiagnosisDetail, DiagnosisSummary, Page, Subject
from app.services import diagnosis_service as service
from app.services.ownership import require_owner

router = APIRouter(prefix="/diagnoses", tags=["diagnoses"])


@router.get("", response_model=Page[DiagnosisSummary])
async def diagnoses(
    db: Db,
    user: CurrentUser,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: str = "",
    table_name: str | None = None,
    primary_code: str | None = None,
    subject_type: Subject | None = None,
):
    return await service.diagnoses(
        db, user, page, page_size, table_name, primary_code, subject_type, q
    )


@router.get("/{record_id}", response_model=DiagnosisDetail)
async def detail(record_id: str, db: Db, user: CurrentUser):
    return await require_owner(db, DiagnosisRecord, record_id, user)


@router.get("/{record_id}/export")
async def export(
    record_id: str, db: Db, user: CurrentUser, format: Literal["markdown"] = "markdown"
):
    record = await require_owner(db, DiagnosisRecord, record_id, user)
    return Response(
        record.markdown_report or "",
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{record.id}.md"'},
    )


@router.delete("/{record_id}", status_code=204)
async def delete(record_id: str, db: Db, user: CurrentUser):
    await service.delete_record(db, user, record_id)
    return Response(status_code=204)

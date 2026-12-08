from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.deps import Db
from app.core.errors import AppError

from . import (
    auth,
    diagnoses,
    manuals,
    metrics,
    runs,
    sessions,
    telemetry,
    traces,
    users,
    voice,
)

router = APIRouter(prefix="/api/v1")
router.include_router(auth.router)
router.include_router(voice.router)
router.include_router(users.router)
router.include_router(sessions.router)
router.include_router(runs.router)
router.include_router(diagnoses.router)
router.include_router(traces.router)
router.include_router(metrics.router)
router.include_router(manuals.router)
router.include_router(telemetry.router)


@router.get("/health")
async def health(db: Db):
    try:
        await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError) as exc:
        raise AppError(503, "DATABASE_UNAVAILABLE", "业务数据库不可用") from exc
    return {"status": "ok", "checks": {"app_database": "ok"}}

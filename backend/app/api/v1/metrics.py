from hmac import compare_digest
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from prometheus_client import generate_latest

from app.core.deps import Config, Db, bearer, get_current_user, require_admin

router = APIRouter(tags=["metrics"])


@router.get("/metrics", response_class=Response)
async def metrics(
    request: Request,
    db: Db,
    settings: Config,
    auth: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    token = settings.metrics_token.get_secret_value()
    if not (
        auth and token and compare_digest(auth.credentials.encode(), token.encode())
    ):
        require_admin(await get_current_user(db, settings, auth))
    return Response(
        generate_latest(request.app.state.metrics.registry),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )

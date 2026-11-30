from fastapi import APIRouter, Request, Response

from app.core.deps import Config, CurrentUser, Db
from app.schemas.users import Login, PublicUser, Refresh, Register, TokenPair
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


def client_info(request: Request):
    agent = request.headers.get("user-agent")
    return {
        "user_agent": agent[:255] if agent else None,
        "ip_address": request.client.host[:64] if request.client else None,
    }


@router.post("/register", status_code=201, response_model=PublicUser)
async def register(data: Register, db: Db):
    return await auth_service.create_user(db, data)


@router.post("/login")
async def login(data: Login, request: Request, db: Db, settings: Config) -> TokenPair:
    return await auth_service.login(db, data, settings, **client_info(request))


@router.post("/refresh")
async def refresh(
    data: Refresh, request: Request, db: Db, settings: Config
) -> TokenPair:
    return await auth_service.rotate(
        db, data.refresh_token.get_secret_value(), settings, **client_info(request)
    )


@router.post("/logout", status_code=204)
async def logout(data: Refresh, db: Db, user: CurrentUser) -> Response:
    await auth_service.logout(db, user, data.refresh_token.get_secret_value())
    return Response(status_code=204)

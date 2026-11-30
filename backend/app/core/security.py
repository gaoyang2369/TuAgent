import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
from pwdlib import PasswordHash

from .config import Settings
from .errors import AppError, unauthorized

passwords = PasswordHash.recommended()


def utc_now() -> datetime:
    """Naive UTC matches DATETIME(3) on both supported databases."""
    return datetime.now(UTC).replace(tzinfo=None)


def access_token(user_id: str, settings: Settings) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": user_id,
            "iat": now,
            "exp": now + timedelta(minutes=settings.jwt_access_minutes),
            "jti": str(uuid4()),
            "type": "access",
        },
        settings.jwt_secret_key.get_secret_value(),
        algorithm="HS256",
    )


def access_subject(token: str, settings: Settings) -> str:
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret_key.get_secret_value(),
            algorithms=["HS256"],
            options={"require": ["sub", "iat", "exp", "jti", "type"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "TOKEN_EXPIRED", "访问令牌已过期") from exc
    except jwt.InvalidTokenError as exc:
        raise unauthorized() from exc
    if claims["type"] != "access":
        raise unauthorized()
    return claims["sub"]


def new_refresh_token() -> str:
    return "rt_" + secrets.token_urlsafe(48)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

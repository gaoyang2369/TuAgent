from datetime import timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import AppError, not_found, unauthorized
from app.core.security import (
    access_token,
    new_refresh_token,
    passwords,
    token_hash,
    utc_now,
)
from app.models.tables import RefreshToken, User
from app.schemas.users import Login, PublicUser, Register, Role, TokenPair


async def create_user(
    db: AsyncSession, data: Register, *, role: Role = "engineer"
) -> User:
    user = User(
        username=data.username,
        email=data.email,
        display_name=data.display_name or data.username,
        role=role,
        password_hash=await run_in_threadpool(
            passwords.hash, data.password.get_secret_value()
        ),
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        conflict = await db.scalar(
            select(User.id)
            .where(or_(User.username == data.username, User.email == data.email))
            .limit(1)
        )
        if conflict is None:
            raise
        raise AppError(409, "DUPLICATE_RESOURCE", "用户名或邮箱已存在") from exc
    await db.refresh(user)
    return user


async def issue_pair(
    db: AsyncSession,
    user: User,
    settings: Settings,
    user_agent: str | None,
    ip_address: str | None,
) -> TokenPair:
    token = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=token_hash(token),
            expires_at=utc_now() + timedelta(days=settings.jwt_refresh_days),
            user_agent=user_agent,
            ip_address=ip_address,
        )
    )
    pair = TokenPair(
        access_token=access_token(user.id, settings),
        refresh_token=token,
        expires_in=settings.jwt_access_minutes * 60,
        user=PublicUser.model_validate(user),
    )
    await db.commit()
    return pair


async def login(
    db: AsyncSession,
    data: Login,
    settings: Settings,
    user_agent: str | None,
    ip_address: str | None,
) -> TokenPair:
    identifier = data.username.strip()
    column = User.email if "@" in identifier else User.username
    user = await db.scalar(select(User).where(column == identifier))
    if user is None or not user.is_active:
        raise unauthorized()
    if not await run_in_threadpool(
        passwords.verify, data.password.get_secret_value(), user.password_hash
    ):
        raise unauthorized()
    user.last_login_at = utc_now()
    return await issue_pair(db, user, settings, user_agent, ip_address)


async def rotate(
    db: AsyncSession,
    token: str,
    settings: Settings,
    user_agent: str | None,
    ip_address: str | None,
) -> TokenPair:
    digest = token_hash(token)
    now = utc_now()
    # Claim the old token atomically. Its revocation and the new row commit together.
    claim = await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.token_hash == digest,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > now,
        )
        .values(revoked_at=now)
    )
    if claim.rowcount != 1:
        raise unauthorized()
    user = await db.scalar(
        select(User).join(RefreshToken).where(RefreshToken.token_hash == digest)
    )
    if user is None or not user.is_active:
        raise unauthorized()
    return await issue_pair(db, user, settings, user_agent, ip_address)


async def logout(db: AsyncSession, user: User, token: str):
    row = await db.scalar(
        select(RefreshToken).where(
            RefreshToken.user_id == user.id,
            RefreshToken.token_hash == token_hash(token),
        )
    )
    if row is None:
        raise not_found()
    if row.revoked_at is None:
        row.revoked_at = utc_now()
    await db.commit()

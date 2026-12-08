import asyncio
from datetime import timedelta

import jwt
import pytest
from sqlalchemy import select, update

from app.core.deps import CurrentUser, Db
from app.core.security import passwords, token_hash, utc_now
from app.models.tables import (
    DiagnosisRecord,
    Manual,
    Message,
    RefreshToken,
    RunTrace,
    Session,
    User,
    UserDeviceAssignment,
)
from app.services.device_registry import DEVICES
from app.services.ownership import require_owner, user_scoped_query

PASSWORD = "test-password"


def assert_error(response, status, code):
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert set(error) == {"message", "code", "request_id"}
    assert error["code"] == code and error["message"]
    assert error["request_id"] == response.headers["X-Request-Id"]
    assert error["request_id"].startswith("req_")


async def register(client, name="engineer", **extra):
    return await client.post(
        "auth/register",
        json={
            "username": name,
            "email": f"{name}@example.com",
            "password": PASSWORD,
            **extra,
        },
    )


async def login(client, identifier="engineer", password=PASSWORD):
    return await client.post(
        "auth/login", json={"username": identifier, "password": password}
    )


def bearer(pair):
    return {"Authorization": "Bearer " + pair["access_token"]}


async def account(client, name="engineer", *, role="engineer", devices=None):
    created = await register(client, name)
    assert created.status_code == 201 and created.json()["role"] == "guest"
    uid = created.json()["id"]
    async with client.test_sessions.begin() as db:
        await db.execute(update(User).where(User.id == uid).values(role=role))
        if role == "engineer":
            sources = [d.table_name for d in DEVICES] if devices is None else devices
            db.add_all(
                [UserDeviceAssignment(user_id=uid, table_name=s) for s in sources]
            )
    response = await login(client, name)
    assert response.status_code == 200, response.text
    return response.json()


async def refresh(client, token):
    return await client.post("auth/refresh", json={"refresh_token": token})


async def test_health(client):
    response = await client.get("health")
    assert response.json() == {"status": "ok", "checks": {"app_database": "ok"}}
    assert response.headers["X-Request-Id"]


async def test_register_and_login(client, app):
    created = await register(client, role="admin", display_name="工程师")
    assert created.status_code == 201 and created.json()["role"] == "guest"
    for identifier in ("engineer", "engineer@example.com"):
        result = await login(client, identifier)
        assert result.status_code == 200
        pair = result.json()
        assert pair["token_type"] == "bearer" and pair["expires_in"] == 1800
        assert (
            pair["user"]["last_login_at"] and pair["user"]["display_name"] == "工程师"
        )
        assert "password_hash" not in pair["user"]
    async with app.state.sessions() as db:
        user = await db.scalar(select(User))
        assert user.last_login_at and user.password_hash.startswith("$argon2")
        assert passwords.verify(PASSWORD, user.password_hash)
        stored = await db.scalar(
            select(RefreshToken).where(
                RefreshToken.token_hash == token_hash(pair["refresh_token"])
            )
        )
        assert stored and stored.user_id == user.id
        assert stored.token_hash != pair["refresh_token"]


@pytest.mark.parametrize(
    "name,email",
    [("ENGINEER", "different@example.com"), ("other", "engineer@example.com")],
)
async def test_duplicates(client, name, email):
    assert (await register(client)).status_code == 201
    assert_error(await register(client, name, email=email), 409, "DUPLICATE_RESOURCE")


async def test_bad_credentials_and_disabled_account(client, app):
    pair = await account(client)
    assert_error(await login(client, password="incorrect"), 401, "UNAUTHORIZED")
    assert_error(await login(client, "unknown"), 401, "UNAUTHORIZED")
    async with app.state.sessions.begin() as db:
        await db.execute(update(User).values(is_active=False))
    assert_error(await login(client), 401, "UNAUTHORIZED")
    assert_error(await refresh(client, pair["refresh_token"]), 401, "UNAUTHORIZED")
    assert_error(
        await client.get("users/me", headers=bearer(pair)), 401, "UNAUTHORIZED"
    )


async def test_invalid_access_tokens(client, app):
    pair = await account(client)
    secret = app.state.settings.jwt_secret_key.get_secret_value()
    claims = jwt.decode(pair["access_token"], secret, algorithms=["HS256"])
    for token, code in [
        (jwt.encode({**claims, "exp": 1}, secret, algorithm="HS256"), "TOKEN_EXPIRED"),
        (jwt.encode(claims, secret[::-1], algorithm="HS256"), "UNAUTHORIZED"),
    ]:
        assert_error(
            await client.get("users/me", headers={"Authorization": f"Bearer {token}"}),
            401,
            code,
        )
    assert_error(await client.get("users/me"), 401, "UNAUTHORIZED")


async def test_refresh_rotation_and_logout(client):
    old = await account(client)
    rotated = await refresh(client, old["refresh_token"])
    assert rotated.status_code == 200
    new = rotated.json()
    assert all(old[k] != new[k] for k in ("access_token", "refresh_token"))
    assert_error(await refresh(client, old["refresh_token"]), 401, "UNAUTHORIZED")
    body = {"refresh_token": new["refresh_token"]}
    assert_error(await client.post("auth/logout", json=body), 401, "UNAUTHORIZED")
    other = await account(client, "other")
    assert_error(
        await client.post("auth/logout", headers=bearer(other), json=body),
        404,
        "NOT_FOUND",
    )
    result = await client.post("auth/logout", headers=bearer(new), json=body)
    assert result.status_code == 204
    assert_error(await refresh(client, new["refresh_token"]), 401, "UNAUTHORIZED")


async def test_refresh_concurrent_single_winner(client, app):
    pair = await account(client)
    first, second = await asyncio.gather(
        *(refresh(client, pair["refresh_token"]) for _ in range(2))
    )
    success, denied = sorted((first, second), key=lambda r: r.status_code)
    assert success.status_code == 200
    assert_error(denied, 401, "UNAUTHORIZED")
    async with app.state.sessions() as db:
        tokens = (await db.scalars(select(RefreshToken))).all()
        assert len(tokens) == 2 and sum(t.revoked_at is None for t in tokens) == 1


async def test_expired_refresh(client, app):
    pair = await account(client)
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(RefreshToken).values(expires_at=utc_now() - timedelta(minutes=1))
        )
    assert_error(await refresh(client, pair["refresh_token"]), 401, "UNAUTHORIZED")


async def test_rbac_and_admin_filters(client, app):
    engineer = await account(client)
    admin = await account(client, "boss")
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(User).where(User.id == admin["user"]["id"]).values(role="admin")
        )
    engineer_path = "admin/users/" + engineer["user"]["id"]
    admin_path = "admin/users/" + admin["user"]["id"]
    assert_error(
        await client.get("admin/users", headers=bearer(engineer)), 403, "FORBIDDEN"
    )
    assert_error(
        await client.patch(
            admin_path, headers=bearer(engineer), json={"is_active": False}
        ),
        403,
        "FORBIDDEN",
    )
    headers = bearer(admin)
    listing = (
        await client.get("admin/users?page=2&page_size=1", headers=headers)
    ).json()
    assert (listing["total"], listing["page"], listing["page_size"]) == (2, 2, 1)
    assert [u["username"] for u in listing["items"]] == ["engineer"]
    filtered = (await client.get("admin/users?q=OSS", headers=headers)).json()
    assert filtered["total"] == 1 and filtered["items"][0]["username"] == "boss"
    for change in [{"role": "guest"}, {"role": "engineer"}, {"is_active": False}]:
        assert_error(
            await client.patch(admin_path, headers=headers, json=change),
            403,
            "FORBIDDEN",
        )
    changed = await client.patch(
        engineer_path, headers=headers, json={"role": "admin", "is_active": False}
    )
    assert changed.status_code == 200
    assert changed.json()["role"] == "admin" and not changed.json()["is_active"]
    assert_error(await login(client), 401, "UNAUTHORIZED")
    assert (
        await client.patch(engineer_path, headers=headers, json={"is_active": True})
    ).status_code == 200
    assert (
        await client.get("admin/users", headers=bearer(engineer))
    ).status_code == 200
    assert_error(
        await client.patch(
            "admin/users/missing", headers=headers, json={"role": "admin"}
        ),
        404,
        "NOT_FOUND",
    )


async def add_resources(db, owner, scopes):
    session = Session(user_id=owner)
    db.add(session)
    await db.flush()
    run = RunTrace(session_id=session.id, user_id=owner, model_name="offline")
    db.add(run)
    await db.flush()
    record = DiagnosisRecord(
        user_id=owner,
        session_id=session.id,
        run_id=run.run_id,
        title="test",
        summary="offline",
        table_name="sim_normal",
        subject_type="normal",
        profile_version="v1",
        requested_range_beijing="today",
        coverage_summary="full",
        record_json={},
    )
    message = Message(session_id=session.id, role="user", seq_no=1, content="test")
    db.add_all([record, message])
    for scope in scopes:
        db.add(
            Manual(
                owner_id=owner,
                scope=scope,
                file_name="a.pdf",
                file_size_bytes=1,
                sha256="0" * 64,
                storage_rel_path="a.pdf",
                document_number="A",
                edition="1",
                device_series="G120",
                control_units_json=[],
                firmware_versions_json=[],
            )
        )
    await db.flush()
    return session, record, message, run


async def test_profile_stats_and_ownership(client, app):
    a = await account(client, "alice")
    b = await account(client, "bob")
    async with app.state.sessions.begin() as db:
        alice = await db.get(User, a["user"]["id"])
        owned = await add_resources(db, alice.id, ["private", "global"])
        foreign = await add_resources(db, b["user"]["id"], ["private", "private"])
        db.add(Session(user_id=alice.id, is_archived=True))
        for obj in owned:
            key = obj.run_id if isinstance(obj, RunTrace) else obj.id
            assert await require_owner(db, type(obj), key, alice) is obj
        for obj in foreign:
            assert (
                obj not in (await db.scalars(user_scoped_query(type(obj), alice))).all()
            )
    response = await client.get("users/me", headers=bearer(a))
    assert response.status_code == 200
    assert response.json()["id"] == a["user"]["id"]
    assert response.json()["stats"] == {
        "session_count": 1,
        "diagnosis_record_count": 1,
        "private_manual_count": 1,
    }

    # Test-only route exercises the service and the real HTTP error handler.
    @app.get("/api/v1/test-owned/{kind}/{key}")
    async def owned_lookup(kind: str, key: str, db: Db, user: CurrentUser):
        model = {"session": Session, "record": DiagnosisRecord}[kind]
        return (await require_owner(db, model, key, user)).id

    for kind, obj in zip(("session", "record"), foreign):
        for key in (obj.id, "missing"):
            assert_error(
                await client.get(f"test-owned/{kind}/{key}", headers=bearer(a)),
                404,
                "NOT_FOUND",
            )
        assert (
            await client.get(f"test-owned/{kind}/{obj.id}", headers=bearer(b))
        ).json() == obj.id


async def test_error_envelope(client, app):
    assert_error(
        await client.post("auth/register", json={"password": "redacted"}),
        400,
        "VALIDATION_ERROR",
    )
    assert_error(await client.get("missing"), 404, "NOT_FOUND")
    assert_error(await client.delete("health"), 405, "METHOD_NOT_ALLOWED")

    @app.get("/api/v1/test-error")
    async def unexpected():
        raise RuntimeError("private detail")

    response = await client.get("test-error")
    assert_error(response, 500, "INTERNAL_ERROR")
    assert "private detail" not in response.text

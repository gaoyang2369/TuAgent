import sqlite3
from contextlib import closing

import pytest
from sqlalchemy.engine import make_url
from test_auth_and_isolation import account, add_resources, assert_error, bearer
from test_realtime_monitor import MonitorTelemetry

from alembic import command
from app.services.device_registry import DEVICES

FIRST, _, THIRD, _ = (device.table_name for device in DEVICES)


def test_populated_migration_preserves_dependencies(db_url, migration_config):
    command.upgrade(migration_config, "0004")
    with closing(sqlite3.connect(make_url(db_url).database)) as db:
        db.execute(
            "INSERT INTO users(id,username,email,display_name,password_hash) VALUES('u','e','e@test','e','test')"
        )
        db.execute("INSERT INTO sessions(id,user_id) VALUES('s','u')")
        db.commit()
        command.upgrade(migration_config, "head")
        assert db.execute("SELECT role FROM users").fetchone() == ("engineer",)
        db.execute(
            "INSERT INTO users(id,username,email,display_name,password_hash) VALUES('g','g','g@test','g','test')"
        )
        assert db.execute("SELECT role FROM users WHERE id='g'").fetchone() == (
            "guest",
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE users SET role='unknown' WHERE id='g'")
        db.commit()
        command.downgrade(migration_config, "0004")
        assert db.execute(
            "SELECT role,is_active FROM users WHERE id='g'"
        ).fetchone() == ("engineer", 0)
        assert db.execute("SELECT id,user_id FROM sessions").fetchall() == [("s", "u")]
        command.upgrade(migration_config, "head")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


async def test_guest_read_scope_and_private_resources(client, app):
    pair = await account(client, "visitor", role="guest")
    auth = bearer(pair)
    profile = (await client.get("users/me", headers=auth)).json()
    assert set(profile["permissions"]) == {
        "telemetry:read",
        "agent:query_stats",
        "manual:read_global",
    }
    assert set(profile["allowed_sources"]) == {d.table_name for d in DEVICES}
    async with app.state.sessions.begin() as db:
        await add_resources(db, pair["user"]["id"], ["global", "private"])
    manuals = (await client.get("manuals", headers=auth)).json()
    assert [m["scope"] for m in manuals["items"]] == ["global"]
    mid = manuals["items"][0]["id"]
    for method, path in [
        ("GET", "diagnoses"),
        ("GET", "diagnoses/unknown"),
        ("GET", "diagnoses/unknown/export"),
        ("DELETE", "diagnoses/unknown"),
        ("POST", f"manuals/{mid}/rebuild"),
        ("DELETE", f"manuals/{mid}"),
        ("GET", "admin/users"),
    ]:
        assert_error(await client.request(method, path, headers=auth), 403, "FORBIDDEN")
    assert_error(
        await client.post(
            "manuals/upload", headers=auth, files={"file": ("a.pdf", b"%PDF-test")}
        ),
        403,
        "FORBIDDEN",
    )
    assert (await client.post("sessions", headers=auth, json={})).json()[
        "manual_scope"
    ] == "global"
    assert_error(
        await client.post("sessions", headers=auth, json={"manual_scope": "private"}),
        403,
        "FORBIDDEN",
    )


async def test_assignment_replacement_and_revocation(client, app):
    engineer = await account(client, devices=[])
    auth = bearer(engineer)
    uid = engineer["user"]["id"]
    admin = bearer(await account(client, "manager", role="admin"))
    path = f"admin/users/{uid}/devices"
    app.state.telemetry_source = MonitorTelemetry()
    for endpoint in ("sources", "overview"):
        assert (await client.get(f"telemetry/{endpoint}", headers=auth)).json()[
            "items"
        ] == []
    for endpoint in ("metadata", "events", "series?fields=dc_voltage", "health"):
        assert_error(
            await client.get(f"telemetry/sources/{FIRST}/{endpoint}", headers=auth),
            403,
            "FORBIDDEN",
        )
    for _ in range(2):
        assert (
            await client.put(path, headers=admin, json={"table_names": [FIRST, FIRST]})
        ).json() == {"user_id": uid, "assigned_devices": [FIRST]}
    assert_error(
        await client.put(path, headers=admin, json={"table_names": [THIRD, "invalid"]}),
        400,
        "VALIDATION_ERROR",
    )
    for endpoint in ("sources", "overview"):
        assert [
            item["table_name"]
            for item in (
                await client.get(f"telemetry/{endpoint}", headers=auth)
            ).json()["items"]
        ] == [FIRST]
    listed = (await client.get("admin/users?q=engineer", headers=admin)).json()["items"]
    assert listed[0]["assigned_devices"] == [FIRST]
    assert_error(
        await client.post("sessions", headers=auth, json={"default_source": THIRD}),
        403,
        "FORBIDDEN",
    )
    sid = (
        await client.post("sessions", headers=auth, json={"default_source": FIRST})
    ).json()["id"]
    assert_error(
        await client.patch(
            f"sessions/{sid}", headers=auth, json={"default_source": THIRD}
        ),
        403,
        "FORBIDDEN",
    )
    async with app.state.sessions.begin() as db:
        _, record, *_ = await add_resources(db, uid, [])
        rid = record.id
    assert (await client.get(f"diagnoses/{rid}", headers=auth)).status_code == 200
    assert (
        await client.put(path, headers=admin, json={"table_names": []})
    ).status_code == 200
    assert (await client.get("diagnoses", headers=auth)).json()["total"] == 0
    for method, endpoint in [("GET", rid), ("GET", rid + "/export"), ("DELETE", rid)]:
        assert_error(
            await client.request(method, "diagnoses/" + endpoint, headers=auth),
            403,
            "FORBIDDEN",
        )
    for endpoint, body in [("runs", {"prompt": "继续"}), ("continue", None)]:
        assert_error(
            await client.post(f"sessions/{sid}/{endpoint}", headers=auth, json=body),
            403,
            "FORBIDDEN",
        )

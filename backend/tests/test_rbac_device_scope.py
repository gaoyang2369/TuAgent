import json
import sqlite3
from contextlib import closing

import pytest
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from test_auth_and_isolation import account, add_resources, assert_error, bearer
from test_conversations import events
from test_realtime_monitor import MonitorTelemetry
from tuagent import AssistantMessage, ModelReply, ModelToolResult, ToolCall

from alembic import command
from app.services import agent_factory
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


@pytest.mark.parametrize("role", ["guest", "engineer"])
async def test_model_calls_respect_scope_before_execution(
    client, app, monkeypatch, role
):
    app.state.settings.llm_api_key = SecretStr("fixture")
    source = MonitorTelemetry()
    app.state.agent_factory.source = source
    seen = []

    class Provider:
        async def stream(self, request):
            if isinstance(request.messages[-1], ModelToolResult):
                yield ModelReply(AssistantMessage("完成"))
                return
            seen.append(request)
            if role == "engineer":
                calls = [
                    ToolCall(
                        "t",
                        "query_telemetry",
                        json.dumps(
                            {
                                "table_name": THIRD,
                                "fields": ["dc_voltage"],
                                "mode": "window",
                                "last_seconds": 60,
                            }
                        ),
                    )
                ]
            else:
                calls = [
                    ToolCall(name, "load_skill", json.dumps({"name": name}))
                    for name in ("operational-report", "fault-diagnosis")
                ]
            yield ModelReply(AssistantMessage(tool_calls=tuple(calls)), "tool_calls")

    monkeypatch.setattr(
        agent_factory, "ChatCompletionsProvider", lambda *a, **k: Provider()
    )
    auth = bearer(await account(client, role=role, devices=[FIRST]))
    sid = (await client.post("sessions", headers=auth, json={})).json()["id"]
    frames = events(
        await client.post(
            f"sessions/{sid}/runs", headers=auth, json={"prompt": "分析设备"}
        )
    )
    assert frames[-1][1]["status"] == "completed"
    detail = (await client.get(f"sessions/{sid}", headers=auth)).json()
    results = [m for m in detail["messages"] if m["role"] == "tool_result"]
    names = {t.name for t in seen[0].tools}
    if role == "guest":
        assert names.isdisjoint({"submit_diagnosis_record", "search_diagnosis_history"})
        assert all(
            json.loads(m["content"])["available_skills"] == ["telemetry-analysis"]
            for m in results
        )
        assert "游客只读权限" in seen[0].system_prompt
    else:
        assert results[0]["error_code"] == "FORBIDDEN_DEVICE"
        assert results[0]["details_json"]["status"] == "forbidden_device"
        assert THIRD not in seen[0].system_prompt
        assert {"search_diagnosis_history", "submit_diagnosis_record"} <= names
    assert source.reads == 0


async def test_automatic_device_history_is_checked_after_revocation(client, app):
    from test_conversations import ScriptedProvider, factory

    engineer = await account(client)
    auth = bearer(engineer)
    admin = bearer(await account(client, "manager", role="admin"))
    sid = (await client.post("sessions", headers=auth, json={})).json()["id"]
    path = f"sessions/{sid}"
    app.state.agent_factory = factory(ScriptedProvider())
    app.state.settings.enable_run_flight_recorder = True
    frames = events(
        await client.post(path + "/runs", headers=auth, json={"prompt": "检查设备"})
    )
    rid = frames[0][1]["run_id"]
    # The default source is null; only the persisted tool receipt identifies DEV-03.
    url = "admin/users/" + engineer["user"]["id"] + "/devices"
    assert (
        await client.put(url, headers=admin, json={"table_names": [FIRST]})
    ).status_code == 200
    assert_error(await client.get(path, headers=auth), 403, "FORBIDDEN")
    assert_error(
        await client.post(path + "/runs", headers=auth, json={"prompt": "继续"}),
        403,
        "FORBIDDEN",
    )
    assert_error(await client.get(f"runs/{rid}/replay", headers=auth), 403, "FORBIDDEN")

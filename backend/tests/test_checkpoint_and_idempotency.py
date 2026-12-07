import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from test_auth_and_isolation import account, assert_error, bearer
from test_conversations import ScriptedProvider, events, factory, session
from tuagent import AssistantMessage, ModelReply, ModelUsage

from alembic import command
from app.main import create_app


def test_0002_round_trip_with_existing_trace(db_url, migration_config):
    command.upgrade(migration_config, "0001")
    with closing(sqlite3.connect(make_url(db_url).database)) as db:
        db.execute(
            "INSERT INTO users (id, username, email, display_name, password_hash) "
            "VALUES ('u','u','u@local','User','test')"
        )
        db.execute("INSERT INTO sessions (id,user_id) VALUES ('s','u')")
        db.execute(
            "INSERT INTO run_traces (run_id,session_id,user_id,model_name,status) "
            "VALUES ('r','s','u','test','completed')"
        )
        db.commit()
        command.upgrade(migration_config, "head")
        assert db.execute(
            "SELECT run_id,idempotency_key,heartbeat_at FROM run_traces"
        ).fetchall() == [("r", None, None)]
        assert [
            row[2]
            for row in db.execute("pragma index_info('uk_traces_user_session_idem')")
        ] == ["user_id", "session_id", "idempotency_key"]
        assert [
            row[2] for row in db.execute("pragma index_info('uk_diag_run_tool_call')")
        ] == ["run_id", "source_tool_call_id"]
        command.downgrade(migration_config, "0001")
        assert not {"heartbeat_at", "idempotency_key", "worker_id"}.intersection(
            r[1] for r in db.execute("pragma table_info('run_traces')")
        )
        assert "source_tool_call_id" not in [
            r[1] for r in db.execute("pragma table_info('diagnosis_records')")
        ]
        assert db.execute("select run_id,status from run_traces").fetchone() == (
            "r",
            "completed",
        )
        command.upgrade(migration_config, "head")
        assert db.execute("pragma foreign_key_check").fetchall() == []


async def test_ended_key_replays_only_original_run_and_scopes_by_user_and_session(
    client, app
):
    a = bearer(await account(client, "alpha"))
    b = bearer(await account(client, "beta"))
    path = await session(client, a)
    key = {"Idempotency-Key": "inspection:Ab-1"}
    provider = ScriptedProvider()
    app.state.agent_factory = factory(provider)
    data = {"prompt": " 巡检 ", "override_source": "sim_normal"}
    first = events(await client.post(path + "/runs", headers=a | key, json=data))
    rid = first[0][1]["run_id"]
    assert len(provider.inputs) == 3
    await client.post(path + "/runs", headers=a, json={"prompt": "follow up"})
    before = (await client.get(path, headers=a)).json()
    replay = events(
        await client.post(
            path + "/runs", headers=a | key, json={**data, "prompt": "巡检"}
        )
    )
    assert [k for k, _ in replay] == [
        "run_start",
        "text_delta",
        "diagnosis_record",
        "run_end",
    ]
    assert replay[0][1]["replayed"] and replay[1][1]["delta"] == "完成"
    assert replay[2][1]["record_id"] == first[-2][1]["record_id"]
    assert all(
        v["sequence"] == i and v["run_id"] == rid for i, (_, v) in enumerate(replay, 1)
    )
    assert (await client.get(path, headers=a)).json() == before
    assert len(provider.inputs) == 4
    for suffix, body in (
        ("/runs", {"prompt": "other"}),
        ("/runs", {"prompt": "巡检"}),
        ("/continue", None),
    ):
        assert_error(
            await client.post(path + suffix, headers=a | key, json=body),
            409,
            "IDEMPOTENCY_CONFLICT",
        )
    assert_error(
        await client.post(path + "/runs", headers=b | key, json=data), 404, "NOT_FOUND"
    )
    for owner in (a, b):
        other = await session(client, owner)
        response = events(
            await client.post(other + "/runs", headers=owner | key, json=data)
        )
        assert "replayed" not in response[0][1] and response[0][1]["run_id"] != rid
    preflight = await client.options(
        path + "/runs",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Idempotency-Key",
        },
    )
    assert preflight.status_code == 200
    for bad in ("", "with space", "x" * 129):
        assert_error(
            await client.post(
                path + "/runs", headers=a | {"Idempotency-Key": bad}, json=data
            ),
            400,
            "VALIDATION_ERROR",
        )


class PauseAfterArchive(ScriptedProvider):
    async def stream(self, request):
        if len(self.inputs) == 2:
            self.started.set()
            await asyncio.Event().wait()
        async for event in super().stream(request):
            yield event


async def test_reused_submit_call_id_keeps_both_receipts_and_one_archive(client, app):
    class RepeatArchive(ScriptedProvider):
        async def stream(self, request):
            if len(self.inputs) == 2:
                self.inputs.append(request.messages)
                yield ModelReply(
                    request.messages[-2], "tool_calls", ModelUsage(3, 2, 5)
                )
            else:
                async for event in super().stream(request):
                    yield event

    auth = bearer(await account(client))
    path = await session(client, auth)
    app.state.agent_factory = factory(RepeatArchive())
    frames = events(
        await client.post(path + "/runs", headers=auth, json={"prompt": "核查"})
    )
    assert frames[-1][1]["status"] == "completed"
    assert sum(k == "diagnosis_record" for k, _ in frames) == 1
    detail = (await client.get(path, headers=auth)).json()
    assert (detail["message_count"], detail["total_tokens"]) == (8, 20)
    receipts = [m for m in detail["messages"] if m["tool_call_id"] == "submit"]
    assert [m["details_json"]["status"] for m in receipts] == ["accepted", "accepted"]
    assert len(detail["diagnosis_records"]) == 1


async def test_restart_from_durable_turn_and_idempotent_continue(client, app):
    auth = bearer(await account(client))
    path = await session(client, auth)
    key = auth | {"Idempotency-Key": "original"}
    data = {"prompt": "诊断并归档"}
    waiting = PauseAfterArchive()
    app.state.agent_factory = factory(waiting)
    pending = asyncio.create_task(client.post(path + "/runs", headers=key, json=data))
    try:
        await asyncio.wait_for(waiting.started.wait(), 5)
        detail = (await client.get(path, headers=auth)).json()
        assert (detail["message_count"], detail["total_tokens"]) == (5, 10)
        (archived,) = detail["diagnosis_records"]
        rid = archived["run_id"]
        busy = await client.post(path + "/runs", headers=key, json=data)
        assert (
            busy.status_code == 409 and busy.json()["error"]["code"] == "SESSION_BUSY"
        )
        assert busy.json()["error"]["details"]["run_id"] == rid
        assert_error(
            await client.post(path + "/runs", headers=key, json={"prompt": "changed"}),
            409,
            "IDEMPOTENCY_CONFLICT",
        )
        # Freeze the committed database while the next model turn is still blocked.
        # A new application sees precisely the state that survives process loss.
        image = Path(app.state.settings.business_url.database).with_name("restart.db")
        with (
            closing(sqlite3.connect(app.state.settings.business_url.database)) as src,
            closing(sqlite3.connect(image)) as dst,
        ):
            src.backup(dst)
            row = dst.execute(
                "select status,turns_count,tool_calls_count,total_tokens,"
                "last_checkpoint_at,heartbeat_at,worker_id from run_traces"
            ).fetchone()
            assert row[:4] == ("running", 2, 2, 10) and all(row[4:])
            assert dst.execute(
                "select source_tool_call_id from diagnosis_records"
            ).fetchone() == ("submit",)
    finally:
        for run in list(app.state.runs.by_id.values()):
            run.abort()
        await asyncio.wait_for(pending, 5)

    settings = app.state.settings.model_copy(
        update={
            "app_database_url": SecretStr("sqlite+aiosqlite:///" + image.as_posix())
        }
    )
    restarted = create_app(settings)

    class Finish:
        def __init__(self):
            self.requests = []

        async def stream(self, request):
            self.requests.append(request)
            yield ModelReply(AssistantMessage("恢复完成"), usage=ModelUsage(2, 1, 3))

    model = Finish()
    restarted.state.agent_factory = factory(model)
    async with (
        restarted.router.lifespan_context(restarted),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restarted), base_url="http://test/api/v1/"
        ) as fresh,
    ):
        trace = (await fresh.get(f"runs/{rid}/trace", headers=auth)).json()
        assert (trace["status"], trace["error_code"]) == (
            "failed",
            "process_interrupted",
        )
        assert trace["finished_at"] and trace["total_tokens"] == 10
        failed = events(await fresh.post(path + "/runs", headers=key, json=data))
        assert failed[-1][1]["can_continue"] and failed[0][1]["replayed"]
        assert [k for k, _ in failed] == [
            "run_start",
            "diagnosis_record",
            "error",
            "run_end",
        ]
        resume_key = auth | {"Idempotency-Key": "resume"}
        end = events(await fresh.post(path + "/continue", headers=resume_key))[-1][1]
        assert end["status"] == "completed"
        replay = events(await fresh.post(path + "/continue", headers=resume_key))
        assert replay[0][1]["replayed"] and replay[-1][1]["run_id"] == end["run_id"]
        assert [k for k, _ in replay] == ["run_start", "text_delta", "run_end"]
        assert len(model.requests) == 1 and len(model.requests[0].messages) == 5
        detail = (await fresh.get(path, headers=auth)).json()
        assert (detail["message_count"], detail["total_tokens"]) == (6, 13)
        assert [m["seq_no"] for m in detail["messages"]] == list(range(1, 7))
        assert detail["messages"][-1]["content"] == "恢复完成"
        assert [r["id"] for r in detail["diagnosis_records"]] == [archived["id"]]

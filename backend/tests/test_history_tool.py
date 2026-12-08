import json
from datetime import datetime, timedelta

from pydantic import SecretStr
from test_auth_and_isolation import account, bearer
from test_conversations import RECORD, ScriptedProvider, events, factory, session
from tuagent import (
    AssistantMessage,
    ModelReply,
    ModelToolResult,
    ToolCall,
    ToolExecutor,
    ToolRegistry,
)

from app.models.tables import DiagnosisRecord, RunTrace, Session
from app.services import agent_factory
from app.services.history_tool import HistorySearch
from app.services.permission_service import ALL_DEVICES


async def test_authenticated_run_searches_only_own_verified_archives(
    client, app, monkeypatch
):
    alice = bearer(await account(client, "alice"))
    bob = bearer(await account(client, "bob"))
    web_factory = app.state.agent_factory

    async def archive(headers, *, reject=False):
        path = await session(client, headers)
        app.state.agent_factory = factory(ScriptedProvider(reject=reject))
        frames = events(
            await client.post(path + "/runs", headers=headers, json={"prompt": "取证"})
        )
        return [
            data["record_id"] for kind, data in frames if kind == "diagnosis_record"
        ]

    [alice_record] = await archive(alice)
    [bob_record] = await archive(bob)
    assert await archive(alice, reject=True) == []
    app.state.agent_factory = web_factory
    monkeypatch.setattr(app.state.settings, "llm_api_key", SecretStr("offline"))
    results = []

    class Provider:
        async def stream(self, request):
            last = request.messages[-1]
            if isinstance(last, ModelToolResult):
                results.append(last)
                yield ModelReply(AssistantMessage("完成"))
            else:
                call = ToolCall("search", "search_diagnosis_history", last.content)
                yield ModelReply(AssistantMessage(tool_calls=(call,)), "tool_calls")

    monkeypatch.setattr(
        agent_factory, "ChatCompletionsProvider", lambda *a, **kw: Provider()
    )

    async def search(headers, **args):
        path = await session(client, headers)
        frames = events(
            await client.post(
                path + "/runs", headers=headers, json={"prompt": json.dumps(args)}
            )
        )
        assert frames[-1][1]["status"] == "completed"
        assert not any(kind == "diagnosis_record" for kind, _ in frames)
        return results.pop()

    alice_result = await search(
        alice, table_name=RECORD["table_name"], primary_code="f30002"
    )
    payload = json.loads(alice_result.content)
    assert payload["notice"] == "仅作历史参考，当前结论须以本次遥测取证为准"
    [row] = payload["records"]
    assert row == {
        "record_id": alice_record,
        "created_at_beijing": row["created_at_beijing"],
        "device_name": "3# 变频电机",
        "primary_code": "F30002",
        "subject_type": "fault",
        "summary": RECORD["summary"],
        "requested_range_beijing": RECORD["requested_range_beijing"],
    }
    assert datetime.fromisoformat(row["created_at_beijing"]).utcoffset() == timedelta(
        hours=8
    )
    assert [
        r["record_id"] for r in json.loads((await search(bob)).content)["records"]
    ] == [bob_record]
    for args in ({"table_name": "sim_normal"}, {"primary_code": "F07900"}):
        assert json.loads((await search(alice, **args)).content) == {
            **payload,
            "records": [],
        }
    assert (await search(bob, user_id="alice")).is_error


async def test_history_limits_ordering_and_legacy_verified_rows(client, app):
    owner = (await account(client))["user"]["id"]
    async with app.state.sessions.begin() as db:
        session_row = Session(user_id=owner)
        db.add(session_row)
        await db.flush()
        run = RunTrace(session_id=session_row.id, user_id=owner, model_name="offline")
        db.add(run)
        await db.flush()
        for day in range(1, 12):
            # Archives created before Stage K have no source_tool_call_id.
            db.add(
                DiagnosisRecord(
                    user_id=owner,
                    session_id=session_row.id,
                    run_id=run.run_id,
                    created_at=datetime(2026, 12, day, 18),
                    subject_type="normal",
                    title="归档",
                    summary=str(day),
                    table_name="sim_normal",
                    profile_version="v1",
                    requested_range_beijing="窗口",
                    coverage_summary="完整",
                    record_json={},
                )
            )

    registry = ToolRegistry()
    HistorySearch(owner, app.state.sessions, ALL_DEVICES).register(registry)
    executor = ToolExecutor(registry)
    name = "search_diagnosis_history"
    assert executor.is_read_only(name)
    for args, count in (({}, 5), ({"limit": 1}, 1), ({"limit": 10}, 10)):
        result = await executor.execute(ToolCall("read", name, json.dumps(args)))
        rows = json.loads(result.content)["records"]
        assert [row["summary"] for row in rows] == [str(11 - i) for i in range(count)]
        assert rows[0]["created_at_beijing"] == "2026-12-12T02:00:00+08:00"
    for args in (
        {"limit": 0},
        {"limit": 11},
        {"limit": True},
        {"table_name": "unknown"},
    ):
        result = await executor.execute(ToolCall("read", name, json.dumps(args)))
        assert result.error_code == "invalid_arguments"


async def test_history_filter_applies_when_model_omits_source(client, app):
    from test_auth_and_isolation import add_resources
    owner = (await account(client))["user"]["id"]
    async with app.state.sessions.begin() as db:
        await add_resources(db, owner, [])
        _, hidden, *_ = await add_resources(db, owner, [])
        hidden.table_name = "sim_f30002_overvoltage"
    registry = ToolRegistry()
    HistorySearch(owner, app.state.sessions, frozenset({"sim_normal"})).register(registry)
    executor = ToolExecutor(registry)
    result = await executor.execute(ToolCall("a","search_diagnosis_history","{}"))
    assert [r["device_name"] for r in result.details["records"]] == ["1# 变频电机"]
    denied = await executor.execute(ToolCall("b","search_diagnosis_history",json.dumps({"table_name":hidden.table_name})))
    assert denied.error_code == "FORBIDDEN_DEVICE"

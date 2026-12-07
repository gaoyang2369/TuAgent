import asyncio
import json
from uuid import UUID

import pytest
from pydantic import BaseModel
from sqlalchemy import text
from test_auth_and_isolation import account, assert_error, bearer
from tuagent.agent import Agent
from tuagent.diagnosis.record import register_diagnosis_record_tool
from tuagent.diagnosis.report import tool_receipts
from tuagent.messages import AssistantMessage, ToolCall, ToolResultMessage, UserMessage
from tuagent.model import ModelReply, ModelTextDelta, ModelUsage
from tuagent.tools import ToolOutput, ToolRegistry

from app.services.session_service import db_messages_to_tuagent, tuagent_messages_to_db

RECORD = {
    "subject_type": "fault",
    "title": "模拟故障",
    "summary": "核对了触发记录",
    "table_name": "sim_f30002_overvoltage",
    "profile_version": "g120_sim_v1",
    "requested_range_beijing": "模拟窗口",
    "coverage_summary": "完整",
    "events": [
        {
            "event_ref": "row1",
            "code": "F30002",
            "code_field": "fault_code",
            "note": "测试",
        }
    ],
}


class ScriptedProvider:
    def __init__(self, *, block=False, fail=False, reject=False):
        self.block = block
        self.fail = fail
        self.reject = reject
        self.started = asyncio.Event()
        self.inputs = []

    async def stream(self, request):
        self.inputs.append(request.messages)
        if self.block:
            self.started.set()
            await asyncio.Event().wait()
        if self.fail:
            raise RuntimeError("simulated provider failure")
        turn = len(self.inputs)
        usage = ModelUsage(3, 2, 5)
        if turn <= 2:
            if turn == 1:
                call = ToolCall("scan", "find_code_events", "{}")
            else:
                record = (
                    {
                        **RECORD,
                        "events": [{**RECORD["events"][0], "event_ref": "unknown"}],
                    }
                    if self.reject
                    else RECORD
                )
                call = ToolCall("submit", "submit_diagnosis_record", json.dumps(record))
            yield ModelReply(AssistantMessage(tool_calls=(call,)), "tool_calls", usage)
        else:
            yield ModelTextDelta("完成")
            yield ModelReply(AssistantMessage("完成"), usage=usage)


class ScanArgs(BaseModel):
    pass


def factory(provider, options_seen=None, max_turns=8):
    async def scan(args, context):
        payload = {
            "status": "ok",
            "source": {
                "table_name": RECORD["table_name"],
                "profile_version": RECORD["profile_version"],
            },
            "code_field": "fault_code",
            "new_trigger_count": 1,
            "events": [{"ref": "row1", "code": "F30002"}],
        }
        return ToolOutput(json.dumps(payload), details=payload)

    def build(options, history):
        if options_seen is not None:
            options_seen.append(options)
        tools = ToolRegistry()
        tools.register("find_code_events", "test read", ScanArgs, scan)
        register_diagnosis_record_tool(tools, lambda: tool_receipts(agent.history))
        agent = Agent(provider, history=history, tools=tools, max_turns=max_turns)
        return agent

    return build


async def session(client, headers, **data):
    response = await client.post("sessions", headers=headers, json=data)
    assert response.status_code == 201, response.text
    return "sessions/" + response.json()["id"]


def events(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["x-accel-buffering"] == "no"
    assert response.headers["cache-control"] == "no-cache"
    frames = []
    for block in response.text.strip().split("\n\n"):
        kind, payload = block.splitlines()
        frames.append(
            (kind.removeprefix("event: "), json.loads(payload.removeprefix("data: ")))
        )
    return frames


async def test_session_crud_and_windows(client):
    a = bearer(await account(client))
    preflight = await client.options(
        "sessions/example",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "DELETE",
        },
    )
    assert (
        preflight.status_code == 200
        and "DELETE" in preflight.headers["access-control-allow-methods"]
    )
    for data in [
        {"default_source": "unknown"},
        {"default_window_mode": "range"},
        {"default_last_seconds": 0},
        {"default_window_mode": "none", "default_last_seconds": 30},
        {"default_window_mode": "range", "default_start_ms": 3, "default_end_ms": 1},
    ]:
        assert_error(
            await client.post("sessions", headers=a, json=data), 400, "VALIDATION_ERROR"
        )
    path = await session(
        client,
        a,
        title="test%case",
        default_window_mode="range",
        default_start_ms=0,
        default_end_ms=3000,
    )
    result = (await client.get(path, headers=a)).json()
    assert result["default_last_seconds"] is None
    assert result["messages"] == result["diagnosis_records"] == []
    await session(client, a, title="other")
    page = (await client.get("sessions?q=%25&page_size=1", headers=a)).json()
    assert page["total"] == 1 and page["items"][0]["title"] == "test%case"
    response = await client.patch(
        path,
        headers=a,
        json={
            "default_window_mode": "last_seconds",
            "default_source": "sim_normal",
            "manual_scope": "private",
            "model_name": "test-model",
            "title": "changed",
        },
    )
    assert (
        response.json()["default_last_seconds"] == 3600
        and response.json()["default_start_ms"] is None
    )
    assert (
        response.json()["default_source"] == "sim_normal"
        and response.json()["model_name"] == "test-model"
    )
    assert_error(
        await client.patch(path, headers=a, json={"default_end_ms": 5}),
        400,
        "VALIDATION_ERROR",
    )
    assert (await client.post(path + "/reset", headers=a)).json()["message_count"] == 0
    assert_error(
        await client.post(path + "/continue", headers=a), 400, "VALIDATION_ERROR"
    )
    assert (await client.delete(path, headers=a)).status_code == 204
    assert_error(await client.get(path, headers=a), 404, "NOT_FOUND")
    assert (await client.get("sessions", headers=a)).json()["total"] == 1


def test_history_round_trip():
    calls = (ToolCall("1", "lookup", '{ "code": "F" }'), ToolCall("2", "lookup", "{}"))
    history = (
        UserMessage("问"),
        AssistantMessage("calling", calls),
        ToolResultMessage("1", "ok", details=[1, {"nested": None}]),
        ToolResultMessage("2", "bad", True, "invalid", False),
        AssistantMessage(""),
    )
    rows = tuagent_messages_to_db(history, "session", "run", 11)
    assert db_messages_to_tuagent(rows) == history
    assert [row.seq_no for row in rows] == list(range(11, 16))
    assert rows[2].tool_name == rows[3].tool_name == "lookup"


async def test_run_archive_trace_and_user_isolation(client, app):
    a, b = bearer(await account(client, "alice")), bearer(await account(client, "bob"))
    path = await session(client, a)
    options = []
    provider = ScriptedProvider()
    app.state.agent_factory = factory(provider, options)
    frames = events(
        await client.post(
            path + "/runs",
            headers=a,
            json={
                "prompt": "现场问题",
                "override_source": "sim_normal",
                "override_window": {"mode": "range", "start_ms": 10, "end_ms": 100},
                "manual_scope": "private",
            },
        )
    )
    assert options[0].source == "sim_normal" and options[0].window.end_ms == 100
    assert (
        options[0].index_dir.name == "index"
        and options[0].index_dir != app.state.settings.default_manual_index_dir
    )
    assert [k for k, v in frames] == [
        "run_start",
        "turn_start",
        "assistant_tool_calls",
        "tool_start",
        "tool_end",
        "turn_end",
        "turn_start",
        "assistant_tool_calls",
        "tool_start",
        "tool_end",
        "turn_end",
        "turn_start",
        "text_delta",
        "turn_end",
        "diagnosis_record",
        "run_end",
    ]
    rid = frames[0][1]["run_id"]
    assert str(UUID(rid)) == rid
    assert all(
        frame["run_id"] == rid and frame["sequence"] == seq
        for seq, (_, frame) in enumerate(frames, 1)
    )
    assert (
        frames[4][1]["tool_name"] == "find_code_events" and not frames[4][1]["is_error"]
    )
    assert frames[-1][1]["status"] == "completed" and not frames[-1][1]["can_continue"]
    usage = {"input_tokens": 9, "output_tokens": 6, "total_tokens": 15}
    assert frames[-1][1]["usage"] == usage
    record_id = frames[-2][1]["record_id"]
    doc = "diagnoses/" + record_id
    trace = f"runs/{rid}/trace"
    result = (await client.get(path, headers=a)).json()
    assert result["title"] == "现场问题" and result["last_message_at"]
    assert result["total_tokens"] == 15 and result["message_count"] == 6
    assert [m["seq_no"] for m in result["messages"]] == list(range(1, 7))
    assert result["messages"][4]["details_json"]["record"]["title"] == RECORD["title"]
    assert result["diagnosis_records"][0]["id"] == record_id
    saved = (await client.get(trace, headers=a)).json()
    assert (saved["turns_count"], saved["tool_calls_count"], saved["total_tokens"]) == (
        3,
        2,
        15,
    )
    assert saved["spans_json"]["run_id"] == rid and saved["duration_ms"] > 0
    assert (
        saved["spans_json"]["turns"][1]["tools"][0]["name"] == "submit_diagnosis_record"
    )
    assert (await client.get("traces", headers=a)).json()["usage"] == usage
    params = {
        "primary_code": "F30002",
        "table_name": RECORD["table_name"],
        "subject_type": "fault",
        "q": "故障",
        "page_size": 1,
    }
    listing = (await client.get("diagnoses", headers=a, params=params)).json()
    assert listing["total"] == 1 and listing["items"][0]["id"] == record_id
    assert (await client.get("diagnoses?q=absent", headers=a)).json()["total"] == 0
    archived = (await client.get(doc, headers=a)).json()
    exported = await client.get(doc + "/export?format=markdown", headers=a)
    assert archived["record_json"] == frames[-2][1]["record"]
    assert archived["markdown_report"] == exported.text
    assert exported.headers["content-type"].startswith("text/markdown")
    assert "attachment" in exported.headers["content-disposition"]
    for method, url, body in [
        ("GET", path, None),
        ("PATCH", path, {"title": "x"}),
        ("DELETE", path, None),
        ("POST", path + "/reset", None),
        ("POST", path + "/runs", {"prompt": "x"}),
        ("POST", path + "/continue", None),
        ("POST", f"runs/{rid}/abort", None),
        ("GET", trace, None),
        ("GET", doc, None),
        ("GET", doc + "/export", None),
        ("DELETE", doc, None),
    ]:
        assert_error(
            await client.request(method, url, json=body, headers=b), 404, "NOT_FOUND"
        )
    for endpoint in ("sessions", "diagnoses", "traces"):
        assert (await client.get(endpoint, headers=b)).json()["total"] == 0
    assert (await client.get("traces", headers=b)).json()["usage"]["total_tokens"] == 0
    assert (await client.delete(doc, headers=a)).status_code == 204
    assert_error(await client.get(doc, headers=a), 404, "NOT_FOUND")
    again = events(
        await client.post(path + "/runs", headers=a, json={"prompt": "follow up"})
    )
    assert again[-1][1]["status"] == "completed"
    assert len(provider.inputs[-1]) == 7
    assert (await client.post(path + "/reset", headers=a)).json()["message_count"] == 0
    assert (await client.get(path, headers=a)).json()["messages"] == []


@pytest.mark.parametrize("stop", ["abort", "archive"])
async def test_active_abort_and_continue(client, app, stop):
    a, b = bearer(await account(client, "alice")), bearer(await account(client, "bob"))
    path = await session(client, a)
    provider = ScriptedProvider(block=True)
    app.state.agent_factory = factory(provider)
    task = asyncio.create_task(
        client.post(path + "/runs", headers=a, json={"prompt": "pending"})
    )
    await asyncio.wait_for(provider.started.wait(), 5)
    try:
        assert_error(
            await client.post(path + "/runs", headers=b, json={"prompt": "foreign"}),
            404,
            "NOT_FOUND",
        )
        for op in ("/runs", "/reset", "/continue"):
            assert_error(
                await client.post(path + op, headers=a, json={"prompt": "duplicate"}),
                409,
                "SESSION_BUSY",
            )
        listing = (await client.get("traces", headers=a)).json()
        assert listing["items"][0]["status"] == "running"
        rid = listing["items"][0]["run_id"]
        assert_error(
            await client.post(f"runs/{rid}/abort", headers=b), 404, "NOT_FOUND"
        )
        if stop == "abort":
            assert (await client.post(f"runs/{rid}/abort", headers=a)).json() == {
                "run_id": rid,
                "status": "aborting",
            }
        else:
            assert (await client.delete(path, headers=a)).status_code == 204
        end = events(await asyncio.wait_for(asyncio.shield(task), 5))[-1][1]
    finally:
        if not task.done():
            for run in list(app.state.runs.by_id.values()):
                run.abort()
            await asyncio.wait_for(task, 5)
    assert end["status"] == "cancelled" and end["can_continue"]
    assert (await client.get(f"runs/{rid}/trace", headers=a)).json()[
        "status"
    ] == "cancelled"
    if stop == "archive":
        assert_error(await client.post(path + "/continue", headers=a), 404, "NOT_FOUND")
    else:
        provider.block = False
        end = events(await client.post(path + "/continue", headers=a))[-1][1]
        assert end["status"] == "completed"
        messages = (await client.get(path, headers=a)).json()["messages"]
        assert [m["content"] for m in messages if m["role"] == "user"] == ["pending"]


@pytest.mark.parametrize("outcome", ["failed", "turn_limit", "rejected"])
async def test_other_outcomes(client, app, outcome):
    a = bearer(await account(client))
    path = await session(client, a)
    provider = ScriptedProvider(fail=outcome == "failed", reject=outcome == "rejected")
    app.state.agent_factory = factory(
        provider, max_turns=1 if outcome == "turn_limit" else 8
    )
    frames = events(
        await client.post(path + "/runs", headers=a, json={"prompt": "test"})
    )
    end = frames[-1][1]
    assert end["status"] == ("completed" if outcome == "rejected" else outcome)
    assert (await client.get(f"runs/{end['run_id']}/trace", headers=a)).json()[
        "status"
    ] == end["status"]
    assert ("error" in [k for k, _ in frames]) == (outcome == "failed")
    assert "diagnosis_record" not in [k for k, _ in frames]
    assert (await client.get("diagnoses", headers=a)).json()["total"] == 0


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
async def test_disconnect_during_tool_settles_and_releases(client, app, spec_version):
    headers = bearer(await account(client))
    path = await session(client, headers)
    entered = asyncio.Event()
    provider = ScriptedProvider()

    async def waiting_scan(args, context):
        entered.set()
        await asyncio.Event().wait()

    def build(options, history):
        tools = ToolRegistry()
        tools.register("find_code_events", "fixture", ScanArgs, waiting_scan)
        return Agent(provider, history=history, tools=tools)

    app.state.agent_factory = build
    app.state.settings.sse_ping_seconds = 1
    incoming = asyncio.Queue()
    incoming.put_nowait(
        {
            "type": "http.request",
            "body": b'{"prompt":"test disconnect"}',
            "more_body": False,
        }
    )
    frames = []
    run = None

    async def send(message):
        nonlocal run
        if message["type"] == "http.response.body" and message.get("body"):
            name, data = message["body"].decode().strip().splitlines()
            frames.append(name)
            if name == "event: run_start":
                run = app.state.runs.by_id[json.loads(data[6:])["run_id"]]
            if name == "event: ping":
                assert entered.is_set()
                incoming.put_nowait({"type": "http.disconnect"})

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": spec_version},
        "method": "POST",
        "scheme": "http",
        "http_version": "1.1",
        "path": "/api/v1/" + path + "/runs",
        "query_string": b"",
        "headers": [
            (b"authorization", headers["Authorization"].encode()),
            (b"content-type", b"application/json"),
        ],
    }
    await asyncio.wait_for(app(scope, incoming.get, send), 6)
    assert "event: tool_start" in frames and "event: ping" in frames
    await asyncio.wait_for(asyncio.shield(run.task), 5)
    assert not app.state.runs.by_id
    trace = (await client.get(f"runs/{run.id}/trace", headers=headers)).json()
    assert trace["status"] == "cancelled" and trace["spans_json"]["turns"][0]["tools"]
    messages = (await client.get(path, headers=headers)).json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "tool_result"]
    assert messages[-1]["tool_call_id"] == "scan" and messages[-1]["is_error"]


async def test_settlement_is_atomic(client, app):
    headers = bearer(await account(client))
    path = await session(client, headers)
    app.state.agent_factory = factory(ScriptedProvider())
    # Fail the archive insert after the SDK has accepted a valid record.
    async with app.state.sessions.begin() as db:
        await db.execute(
            text("""CREATE TRIGGER fail_archive BEFORE INSERT ON diagnosis_records
                                 BEGIN SELECT RAISE(ABORT, 'test rollback'); END""")
        )
    frames = events(
        await client.post(path + "/runs", headers=headers, json={"prompt": "archive"})
    )
    terminal = frames[-1][1]
    assert terminal["error_code"] == "persistence_error"
    assert terminal["can_continue"] and terminal["usage"]["total_tokens"] == 5
    assert "diagnosis_record" not in [name for name, _ in frames]
    detail = (await client.get(path, headers=headers)).json()
    # The failed archive transaction rolls back only its turn. Turn one is durable.
    assert (detail["message_count"], detail["total_tokens"]) == (3, 5)
    assert detail["messages"][-1]["tool_call_id"] == "scan"
    assert detail["diagnosis_records"] == []
    trace = (
        await client.get("runs/" + terminal["run_id"] + "/trace", headers=headers)
    ).json()
    assert trace["status"] == "failed" and trace["finished_at"]
    async with app.state.sessions.begin() as db:
        await db.execute(text("DROP TRIGGER fail_archive"))
    app.state.agent_factory = factory(ScriptedProvider())
    frames = events(
        await client.post(path + "/runs", headers=headers, json={"prompt": "retry"})
    )
    assert frames[-1][1]["status"] == "completed"

"""Offline Web scenarios. Only the model and data sources are fixtures."""

import json
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from test_auth_and_isolation import account, bearer
from test_conversations import events, session
from test_rbac_device_scope import FIRST as A
from test_rbac_device_scope import THIRD as B
from test_realtime_monitor import NOW, MonitorTelemetry, row
from test_tool_sanitizer import ReceiptTelemetry
from tests.fakes import ScriptedModel
from tuagent import (
    AssistantMessage,
    ModelReply,
    ModelToolResult,
    ModelUsage,
    ToolCall,
    UserMessage,
)
from tuagent.telemetry import tools as telemetry_tools

from app.services import agent_factory

USAGE = ModelUsage(3, 2, 5)


def answer(text):
    return ModelReply(AssistantMessage(text), usage=USAGE)


def invoke(call_id, name, **args):
    call = ToolCall(call_id, name, json.dumps(args))
    return ModelReply(AssistantMessage(tool_calls=(call,)), "tool_calls", USAGE)


@pytest.fixture
def offline(app, monkeypatch):
    app.state.settings.llm_api_key = SecretStr("fixture")
    app.state.agent_factory.source = MonitorTelemetry()

    # Keep the raw samples and displayed volts on the same scale.
    def metadata(table, profile):
        return [
            dict(item, scale_factor=1, offset_value=0)
            for item in ReceiptTelemetry().metadata(table, profile)
        ]

    app.state.agent_factory.source.metadata = metadata
    monkeypatch.setattr(
        telemetry_tools, "time", SimpleNamespace(time_ns=lambda: NOW * 1_000_000)
    )

    def script(*steps):
        model = ScriptedModel(*steps)
        monkeypatch.setattr(
            agent_factory, "ChatCompletionsProvider", lambda *a, **k: model
        )
        return model

    return script


async def used(client, auth):
    return (await client.get("users/me/quota", headers=auth)).json()["used_tokens"]


async def turn(client, path, auth, model, prompt, expected, *tools):
    """Check a user turn with one call per intermediate model reply."""
    offset = len(model.requests)
    before = await used(client, auth)
    frames = events(
        await client.post(path + "/runs", headers=auth, json={"prompt": prompt})
    )
    rid = frames[0][1]["run_id"]
    end = frames[-1][1]
    assert frames[0][0] == "run_start" and frames[-1][0] == "run_end"
    assert end["status"] == "completed"
    assert all(
        f["run_id"] == rid and f["sequence"] == i for i, (_, f) in enumerate(frames, 1)
    )
    assert "".join(f["delta"] for k, f in frames if k == "text_delta") == expected
    for kind in ("tool_start", "tool_end"):
        assert [f["tool_name"] for k, f in frames if k == kind] == list(tools)
    for kind, frame in frames:
        if kind == "tool_end":
            assert not frame["is_error"], frame["summary"]
    detail = (await client.get(path, headers=auth)).json()
    rows = [m for m in detail["messages"] if m["run_id"] == rid]
    assert [m["role"] for m in rows] == [
        "user",
        *(["assistant", "tool_result"] * len(tools)),
        "assistant",
    ]
    assert rows[0]["content"] == prompt and rows[-1]["content"] == expected
    requests = model.requests[offset:]
    assert len(requests) == len(tools) + 1
    assert requests[0].messages[-1] == UserMessage(prompt)
    calls = [f["tool_calls"] for k, f in frames if k == "assistant_tool_calls"]
    receipts = rows[2::2]
    for i, receipt in enumerate(receipts):
        previous, current = requests[i].messages, requests[i + 1].messages
        assert current[:-2] == previous
        (call,) = current[-2].tool_calls
        assert calls[i] == rows[2 * i + 1]["tool_calls_json"] == [asdict(call)]
        assert receipt["tool_name"] == call.name == tools[i]
        assert not receipt["is_error"]
        assert current[-1] == ModelToolResult(call.id, receipt["content"], False)
        assert receipt["tool_call_id"] == call.id
    trace = (await client.get(f"runs/{rid}/trace", headers=auth)).json()
    assert trace["status"] == "completed" and trace["session_id"] == path.split("/")[-1]
    assert (trace["turns_count"], trace["tool_calls_count"]) == (
        len(requests),
        len(tools),
    )
    assert [
        t["name"] for step in trace["spans_json"]["turns"] for t in step["tools"]
    ] == list(tools)
    tokens = len(requests) * USAGE.total_tokens
    assert trace["total_tokens"] == end["usage"]["total_tokens"] == tokens
    assert await used(client, auth) == before + tokens
    archived = [r["id"] for r in detail["diagnosis_records"] if r["run_id"] == rid]
    assert len(archived) == tools.count("submit_diagnosis_record")
    assert archived == [f["record_id"] for k, f in frames if k == "diagnosis_record"]
    return detail, receipts, frames


def voltage(call_id, device, seconds):
    return invoke(
        call_id,
        "query_telemetry",
        table_name=device,
        fields=["dc_voltage"],
        mode="window",
        last_seconds=seconds,
    )


async def test_device_correction(client, app, offline):
    owner = bearer(await account(client, devices=[A, B]))
    other = bearer(await account(client, "other", devices=[A]))
    path = await session(client, owner)
    source = app.state.agent_factory.source
    source.rows[A] = [row(NOW - 30_000, dc_voltage=501)]
    source.rows[B] = [row(NOW - 30_000, dc_voltage=781)]
    model = offline(
        answer("请指定设备。"),
        voltage("a", A, 60),
        answer("1# 采样为 501 V。"),
        voltage("b", B, 60),
        answer("3# 采样为 781 V。"),
    )
    history = ()
    cases = [
        ("看近一分钟的母线电压", "请指定设备。", None, None),
        ("查 1# 变频电机", "1# 采样为 501 V。", A, 501),
        ("纠正一下，是 3# 变频电机", "3# 采样为 781 V。", B, 781),
    ]
    for n, (prompt, expected, device, value) in enumerate(cases, 1):
        index = len(model.requests)
        tools = ("query_telemetry",) if device else ()
        detail, receipts, _ = await turn(
            client, path, owner, model, prompt, expected, *tools
        )
        request = model.requests[index]
        assert "当前没有默认设备" in request.system_prompt
        assert request.messages == (*history, UserMessage(prompt)), (
            f"device/1 U{n} history"
        )
        history = (*model.requests[-1].messages, AssistantMessage(expected))
        assert detail["message_count"] == len(history)
        assert detail["total_tokens"] == len(model.requests) * 5
        assert not detail["diagnosis_records"]
        assert source.reads == len(source.scans) == n - 1
        if device:
            (receipt,) = receipts
            assert source.scans[-1][:4] == (device, ("dc_voltage",), NOW - 60_000, NOW)
            args = json.loads(model.requests[-1].messages[-2].tool_calls[0].arguments)
            assert args == {
                "table_name": device,
                "fields": ["dc_voltage"],
                "mode": "window",
                "last_seconds": 60,
            }
            raw = receipt["details_json"]
            visible = json.loads(receipt["content"])
            for page in (raw, visible):
                assert page["source"]["table_name"] == device
                assert page["metadata"]["dc_voltage"]["canonical_unit"] == "V"
                assert [p["values"]["dc_voltage"] for p in page["data"]] == [value]
    assert await used(client, other) == 0

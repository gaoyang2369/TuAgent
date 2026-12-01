import asyncio
import json

import pytest
from test_auth_and_isolation import account, bearer
from test_conversations import events, session
from tuagent import Agent, ToolRegistry
from tuagent.diagnosis.plan import register_plan_tool
from tuagent.events import RunEvent
from tuagent.messages import AssistantMessage, ToolCall
from tuagent.model import ModelReply, ModelToolResult

from app.services.run_events import RunEvents

PLAN = {
    "goal": "检查 1# 变频电机",
    "steps": [
        {
            "id": str(i),
            "title": "读取运行状态",
            "status": "pending",
            "detail": "核对覆盖" * 20,
        }
        for i in range(3)
    ],
}


def observe(bridge, kind, turn=1, **fields):
    bridge.observe(RunEvent(kind, bridge.run_id, 1, turn=turn, **fields))


def queued(bridge):
    result = []
    while not bridge.queue.empty():
        name, data = bridge.queue.get_nowait().strip().splitlines()
        result.append((name[7:], json.loads(data[6:])))
    return result


@pytest.mark.parametrize(
    "failure",
    [
        "json",
        "array",
        "status",
        "schema",
        "extra",
        "result_error",
        "event_error",
        "other_tool",
        "missing",
    ],
)
def test_plan_update_requires_successful_valid_receipt(failure):
    bridge = RunEvents("run")
    call = ToolCall(
        "same", "other" if failure == "other_tool" else "update_plan", json.dumps(PLAN)
    )
    observe(bridge, "message", message=AssistantMessage(tool_calls=(call,)))
    observe(bridge, "tool_start", tool_call_id="same")
    payload = {"status": "ok", **PLAN}
    if failure == "status":
        payload["status"] = "failed"
    elif failure == "schema":
        payload["steps"] = []
    elif failure == "extra":
        payload["run_id"] = "injected"
    content = (
        "{"
        if failure == "json"
        else "[]"
        if failure == "array"
        else json.dumps(payload)
    )
    if failure != "missing":
        observe(
            bridge,
            "message",
            message=ModelToolResult("same", content, failure == "result_error"),
        )
    observe(
        bridge,
        "tool_end",
        tool_call_id="same",
        error_code="fixture" if failure == "event_error" else None,
    )
    assert [name for name, _ in queued(bridge)] == [
        "assistant_tool_calls",
        "tool_start",
        "tool_end",
    ]


async def test_plan_is_emitted_before_next_model_turn_finishes():
    blocked, release = asyncio.Event(), asyncio.Event()

    class Provider:
        turn = 0

        async def stream(self, request):
            self.turn += 1
            if self.turn == 1:
                yield ModelReply(
                    AssistantMessage(
                        tool_calls=(ToolCall("plan", "update_plan", json.dumps(PLAN)),)
                    ),
                    "tool_calls",
                )
            else:
                blocked.set()
                await release.wait()
                yield ModelReply(AssistantMessage("完成"))

    tools = ToolRegistry()
    register_plan_tool(tools)
    agent = Agent(Provider(), tools=tools)
    bridge = RunEvents("live")
    task = asyncio.create_task(agent.run("检查", on_event=bridge.observe))
    try:
        await asyncio.wait_for(blocked.wait(), 3)
        assert not task.done()
        frames = queued(bridge)
        plans = [data for name, data in frames if name == "plan_update"]
        assert len(plans) == 1
        assert plans[0]["goal"] == PLAN["goal"]
        assert plans[0]["steps"] == PLAN["steps"]
        assert len(json.dumps(plans[0], ensure_ascii=False)) > 240
        assert plans[0]["run_id"] == "live" and plans[0]["turn"] == 1
        index = [name for name, _ in frames].index("plan_update")
        assert frames[index - 1][0] == "tool_end"
    finally:
        release.set()
        await asyncio.wait_for(task, 3)


async def test_plan_sse_order_persistence_and_reused_call_ids(client, app):
    auth = bearer(await account(client))
    path = await session(client, auth)

    class Provider:
        turn = 0

        async def stream(self, request):
            self.turn += 1
            if self.turn <= 2:
                steps = [
                    {**step, "status": "done" if self.turn == 2 else "pending"}
                    for step in PLAN["steps"]
                ]
                yield ModelReply(
                    AssistantMessage(
                        tool_calls=(
                            ToolCall(
                                "same",
                                "update_plan",
                                json.dumps({**PLAN, "steps": steps}),
                            ),
                        )
                    ),
                    "tool_calls",
                )
            else:
                yield ModelReply(AssistantMessage("完成"))

    def build(options, history):
        tools = ToolRegistry()
        register_plan_tool(tools)
        return Agent(Provider(), tools=tools, history=history)

    app.state.agent_factory = build
    frames = events(
        await client.post(path + "/runs", headers=auth, json={"prompt": "检查运行"})
    )
    plans = [data for kind, data in frames if kind == "plan_update"]
    assert [data["turn"] for data in plans] == [1, 2]
    assert [data["steps"][0]["status"] for data in plans] == ["pending", "done"]
    rid = frames[0][1]["run_id"]
    for sequence, (_, data) in enumerate(frames, 1):
        assert data["sequence"] == sequence and data["run_id"] == rid
    for i, (kind, _) in enumerate(frames):
        if kind == "plan_update":
            assert frames[i - 1][0] == "tool_end" and frames[i + 1][0] == "turn_end"
    assert frames[-1][1]["status"] == "completed"
    saved = (await client.get(path, headers=auth)).json()
    receipts = [m for m in saved["messages"] if m["role"] == "tool_result"]
    assert [m["details_json"]["steps"][0]["status"] for m in receipts] == [
        "pending",
        "done",
    ]
    assert not saved["diagnosis_records"]

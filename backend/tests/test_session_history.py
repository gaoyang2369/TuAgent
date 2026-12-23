from uuid import uuid4

from test_auth_and_isolation import account, assert_error, bearer
from test_conversations import events, factory, ScriptedProvider, session
from tuagent import AssistantMessage, ToolCall, ToolResultMessage, UserMessage

from app.models.tables import Session
from app.services.session_service import tuagent_messages_to_db


async def page(client, path, auth, **params):
    response = await client.get(path, headers=auth, params={"turns": 1, **params})
    assert response.status_code == 200, response.text
    return response.json()


async def test_turn_boundaries_and_legacy_tool_batches(client, app):
    auth = bearer(await account(client))
    path = await session(client, auth)
    sid = path.split("/")[-1]
    empty = await page(client, path, auth)
    assert empty["messages"] == []
    assert empty["older_cursor"] is empty["latest_cursor"] is None
    calls = tuple(ToolCall(name, "query_telemetry", "{}") for name in ("a", "b"))
    batch = [
        AssistantMessage(tool_calls=calls),
        ToolResultMessage("a", "原文", details={"pdf_page": 2}),
        ToolResultMessage("b", "大回执" * 2048),
    ]
    rid = str(uuid4())
    async with app.state.sessions.begin() as db:
        chat = await db.get(Session, sid)
        for run, messages in [
            (None, [UserMessage("旧问题"), AssistantMessage("旧引用")]),
            (rid, [UserMessage("检查"), *batch, *batch]),
            (str(uuid4()), [AssistantMessage("续跑完成")]),
            (str(uuid4()), [UserMessage("中断")]),
        ]:
            db.add_all(
                tuagent_messages_to_db(messages, sid, run, chat.message_count + 1)
            )
            chat.message_count += len(messages)

    full = (await client.get(path, headers=auth)).json()
    assert "older_cursor" not in full and full["diagnosis_records"] == []
    last = await page(client, path, auth)
    assert last["message_count"] == 11 and last["messages"] == full["messages"][-1:]
    middle = await page(client, path, auth, before=last["older_cursor"])
    assert (
        middle["latest_cursor"] is None and middle["messages"] == full["messages"][2:10]
    )
    first = await page(client, path, auth, before=middle["older_cursor"])
    assert first["older_cursor"] is None and first["messages"] == full["messages"][:2]
    assert (await page(client, path, auth, turns=2))["messages"] == middle[
        "messages"
    ] + last["messages"]
    unchanged = await page(client, path, auth, after=last["latest_cursor"])
    assert (
        unchanged["messages"] == []
        and unchanged["latest_cursor"] == last["latest_cursor"]
    )
    delta = await page(client, path, auth, after=f"6:{rid}")
    assert delta["messages"] == full["messages"][6:]
    for params in [
        {"turns": 0},
        {"turns": 51},
        {"after": last["latest_cursor"]},
        {"turns": 1, "before": "bad"},
        {"turns": 1, "before": f"4:{rid}"},
        {"turns": 1, "after": f"4:{rid}"},
        {"turns": 1, "after": f"5:{rid}"},
        {"turns": 1, "before": last["older_cursor"], "after": last["latest_cursor"]},
    ]:
        assert_error(
            await client.get(path, headers=auth, params=params), 400, "VALIDATION_ERROR"
        )


async def test_append_between_pages_then_reset_and_reuse_sequence(client, app):
    auth = bearer(await account(client))
    path = await session(client, auth)

    async def append(prompt):
        app.state.agent_factory = factory(ScriptedProvider())
        frames = events(
            await client.post(path + "/runs", headers=auth, json={"prompt": prompt})
        )
        assert frames[-1][1]["status"] == "completed"

    await append("历史")
    original = await page(client, path, auth)
    await append("最新")
    head = await page(client, path, auth)
    await append("并发追加")
    older = await page(client, path, auth, before=head["older_cursor"])
    delta = await page(client, path, auth, after=head["latest_cursor"])
    full = (await client.get(path, headers=auth)).json()
    assert older["messages"] + head["messages"] + delta["messages"] == full["messages"]
    assert len(full["diagnosis_records"]) == 3
    assert "diagnosis_records" not in head
    assert (await client.post(path + "/reset", headers=auth)).status_code == 200
    cleared = await page(client, path, auth, before=head["older_cursor"])
    assert cleared["replaced"] and cleared["messages"] == []
    await append("重新开始")
    current = await page(client, path, auth, after=original["latest_cursor"])
    assert current["replaced"] and current["messages"][0]["content"] == "重新开始"
    assert current["message_count"] == original["message_count"]
    assert len((await client.get(path, headers=auth)).json()["diagnosis_records"]) == 4


async def test_unverifiable_history_and_archived_pages(client, app):
    auth = bearer(await account(client, devices=[]))
    for run_id in (None, str(uuid4())):
        path = await session(client, auth)
        sid = path.split("/")[-1]
        async with app.state.sessions.begin() as db:
            chat = await db.get(Session, sid)
            db.add_all(tuagent_messages_to_db([UserMessage("旧数据")], sid, run_id, 1))
            chat.message_count = 1
        for suffix in ("", "?turns=1", "?turns=1&after=1:unknown"):
            assert_error(
                await client.get(path + suffix, headers=auth), 403, "FORBIDDEN"
            )
        assert (await client.delete(path, headers=auth)).status_code == 204
        assert_error(
            await client.get(path + "?turns=1", headers=auth), 404, "NOT_FOUND"
        )

"""Opt-in offline measurements. Invoke explicitly with pytest and HISTORY_MODE=full|paged."""

import json
import os
import tracemalloc
from pathlib import Path
from time import perf_counter
from uuid import UUID

import pytest
from sqlalchemy import delete, event, update
from test_auth_and_isolation import account, bearer
from test_conversations import events, session
from test_web_evaluation import A, answer, offline, scripted_model  # noqa: F401
from tuagent import AssistantMessage, ToolCall, ToolResultMessage, UserMessage
from tuagent.loop import _RunLoop

from app.models.tables import Message, RunTrace, Session
from app.services import runtime_service, session_service


def elapsed(start):
    return round((perf_counter() - start) * 1000, 3)


async def seed(app, sid, count, interrupted):
    calls = tuple(ToolCall(name, "query_telemetry", "{}") for name in ("a", "b"))
    data = {"status": "ok", "source": {"table_name": A}, "data": "1" * 4096}
    receipts = [ToolResultMessage(c.id, json.dumps(data), details=data) for c in calls]
    async with app.state.sessions.begin() as db:
        chat = await db.get(Session, sid)
        for n in range(count):
            rid = str(UUID(int=n + 1))
            batch = [
                UserMessage(f"检查 {n}"),
                AssistantMessage(tool_calls=calls),
                *receipts,
            ]
            if not interrupted or n < count - 1:
                batch.append(AssistantMessage(f"第 {n} 轮检查完成。"))
            db.add_all(
                session_service.tuagent_messages_to_db(batch, sid, rid, 5 * n + 1)
            )
            db.add(
                RunTrace(
                    session_id=sid,
                    run_id=rid,
                    user_id=chat.user_id,
                    model_name="fixture",
                    status="cancelled" if len(batch) == 4 else "completed",
                    spans_json={
                        "access_scope": {
                            "used": [A],
                            "allowed": [A],
                            "privileged": True,
                        }
                    },
                )
            )
        chat.message_count = 5 * count - int(interrupted)
        return chat.message_count


@pytest.mark.parametrize(
    "count,interrupted", [(10, False), (100, False), (1000, False), (100, True)]
)
async def test_measure(client, app, monkeypatch, offline, count, interrupted):  # noqa: F811
    mode = os.environ["HISTORY_MODE"]
    assert mode in ("full", "paged")
    target = Path("build") / mode
    target.mkdir(exist_ok=True, parents=True)
    sample = str(count) + ("-interrupted" if interrupted else "")
    auth = bearer(await account(client, devices=[A]))
    path = await session(client, auth)
    sid = path.split("/")[-1]
    size = await seed(app, sid, count, interrupted)
    metrics = {}
    engine = app.state.sessions.kw["bind"].sync_engine

    @event.listens_for(engine, "before_cursor_execute")
    def start_sql(conn, cursor, stmt, params, ctx, many):
        ctx.start = perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def finish_sql(conn, cursor, stmt, params, ctx, many):
        metrics["sql_ms"] += elapsed(ctx.start)

    def time_async(module, attr, key):
        original = getattr(module, attr)

        async def timed(*args, **kwargs):
            start = perf_counter()
            result = await original(*args, **kwargs)
            metrics[key] = elapsed(start)
            return result

        monkeypatch.setattr(module, attr, timed)

    for service in (session_service, runtime_service):
        time_async(service, "require_history_access", "auth_ms")
    time_async(session_service, "history", "load_ms")
    time_async(_RunLoop, "_prepare_request", "prepare_ms")
    restore = session_service.db_messages_to_tuagent

    def restore_history(rows):
        assert len(rows) == size
        metrics["rows"] = len(rows)
        start = perf_counter()
        messages = restore(rows)
        metrics["restore_ms"] = elapsed(start)
        return messages

    monkeypatch.setattr(session_service, "db_messages_to_tuagent", restore_history)
    model = offline(*(answer("完成") for _ in range(7)))
    stream = model.stream

    async def first_request(request):
        metrics["first_ms"] = elapsed(start)
        metrics["pre_model_sql_ms"] = metrics["sql_ms"]
        async for part in stream(request):
            yield part

    monkeypatch.setattr(model, "stream", first_request)

    async def measure(operation, **params):
        nonlocal start
        metrics.clear()
        metrics.update(operation=operation, sample=i, sql_ms=0)
        if i == 6:
            tracemalloc.start()
        start = perf_counter()
        if operation == "run":
            response = await client.post(
                path + ("/continue" if interrupted else "/runs"),
                headers=auth,
                **({} if interrupted else {"json": {"prompt": "补充"}}),
            )
        else:
            query = {"turns": 10, **params} if mode == "paged" else {}
            response = await client.get(path, headers=auth, params=query)
        metrics["ms"] = elapsed(start)
        if i == 6:
            metrics["peak_bytes"] = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
        assert response.status_code == 200, response.text[:300]
        metrics["bytes"] = len(response.content)
        if operation == "run":
            end = events(response)[-1][1]
            assert end["status"] == "completed", end
            result = end["run_id"]
        else:
            page = response.json()
            metrics["rows"] = len(page["messages"])
            if i == 0:
                (target / f"{sample}-{operation}.json").write_bytes(response.content)
            result = page.get("older_cursor"), page.get("latest_cursor")
        with log.open("a") as f:
            print(json.dumps(metrics), file=f)
        return result

    start = 0
    log = target / f"{sample}.jsonl"
    log.write_text("")
    for i in range(7):  # first, five warm samples, separate allocation profile
        older, tail = await measure("open")
        if older:
            await measure("older", before=older)
        rid = await measure("run")
        _, new_tail = await measure("settle", after=tail)
        await measure("manual", after=new_tail)
        async with app.state.sessions.begin() as db:
            await db.execute(delete(Message).where(Message.run_id == rid))
            await db.execute(delete(RunTrace).where(RunTrace.run_id == rid))
            await db.execute(
                update(Session)
                .where(Session.id == sid)
                .values(message_count=size, total_tokens=0)
            )

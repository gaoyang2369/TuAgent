import asyncio
import sqlite3
from contextlib import closing
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import make_url
from test_auth_and_isolation import account, assert_error, bearer
from test_conversations import ScriptedProvider, events, factory, session

from alembic import command
from app.core.config import ModelPrice
from app.core.errors import AppError
from app.core.security import utc_now
from app.models.tables import RunTrace, User
from app.services.rate_limit import MemoryRateLimiter
from app.services.run_events import RunEvents


def test_0003_preserves_existing_trace_and_restores_0002(db_url, migration_config):
    command.upgrade(migration_config, "0002")
    with closing(sqlite3.connect(make_url(db_url).database)) as db:
        db.execute(
            "INSERT INTO users(id,username,email,display_name,password_hash) VALUES('u','u','u@local','u','test')"
        )
        db.execute("INSERT INTO sessions(id,user_id) VALUES('s','u')")
        db.execute(
            "INSERT INTO run_traces(run_id,user_id,session_id,model_name,total_tokens) VALUES('r','u','s','old',37)"
        )
        db.commit()
        command.upgrade(migration_config, "0003")
        assert db.execute(
            "SELECT total_tokens,estimated_cost_usd FROM run_traces"
        ).fetchone() == (37, 0)
        db.execute("INSERT INTO user_quotas(user_id,daily_token_limit) VALUES('u',100)")
        db.commit()
        command.downgrade(migration_config, "0002")
        assert db.execute("SELECT total_tokens FROM run_traces").fetchone() == (37,)
        assert "estimated_cost_usd" not in {
            row[1] for row in db.execute("PRAGMA table_info(run_traces)")
        }
        assert not db.execute("PRAGMA table_info(user_quotas)").fetchall()
        command.upgrade(migration_config, "head")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


async def admin_account(client, app):
    pair = await account(client, "boss")
    async with app.state.sessions.begin() as db:
        (await db.get(User, pair["user"]["id"])).role = "admin"
    return bearer(pair)


async def test_rate_window_boundary_and_failed_reservation_refund():
    now = [10.0]
    limits = MemoryRateLimiter(2, 1, clock=lambda: now[0])
    await limits.acquire("a", "failed", 1)
    await limits.release("failed", started=False)
    await limits.acquire("a", "first", 1)
    await limits.release("first")
    now[0] = 69.1
    with pytest.raises(AppError) as error:
        await limits.acquire("a", "second", 1)
    assert error.value.headers == {"Retry-After": "1"}
    now[0] = 70
    await limits.acquire("a", "second", 1)
    await limits.acquire("b", "third", 1)


async def test_concurrency_is_global_and_user_scoped_and_released(client, app):
    app.state.rate_limiter = MemoryRateLimiter(2, 10)
    a = await account(client, "alice")
    alice, bob = bearer(a), bearer(await account(client, "bob"))
    admin = await admin_account(client, app)
    patch = await client.patch(
        "admin/users/" + a["user"]["id"] + "/quota",
        json={"max_concurrent_runs": 1},
        headers=admin,
    )
    assert patch.status_code == 200
    first, second = await session(client, alice), await session(client, alice)
    third, fourth = await session(client, bob), await session(client, bob)

    async def start(path, auth):
        return await client.post(path + "/runs", headers=auth, json={"prompt": "test"})

    async def block(path, auth):
        provider = ScriptedProvider(block=True)
        app.state.agent_factory = factory(provider)
        task = asyncio.create_task(start(path, auth))
        await asyncio.wait_for(provider.started.wait(), 5)
        return task

    task_a = await block(first, alice)
    try:
        refused = await start(second, alice)
        assert_error(refused, 429, "RATE_LIMITED")
        assert refused.headers["retry-after"] == "1"
        task_b = await block(third, bob)
        try:
            assert_error(await start(fourth, bob), 429, "RATE_LIMITED")
        finally:
            app.state.runs.by_session[third.split("/")[-1]].abort()
            await task_b
    finally:
        app.state.runs.by_session[first.split("/")[-1]].abort()
        await task_a
    app.state.agent_factory = factory(ScriptedProvider())
    assert events(await start(second, alice))[-1][1]["status"] == "completed"


async def test_rpm_retry_after_and_replay_without_new_admission(client, app):
    app.state.rate_limiter = MemoryRateLimiter(3, 1)
    app.state.settings.sse_queue_maxsize = 1
    auth = bearer(await account(client))
    path = await session(client, auth)
    provider = ScriptedProvider()
    app.state.agent_factory = factory(provider)
    args = {"headers": {**auth, "Idempotency-Key": "same"}, "json": {"prompt": "test"}}
    first = events(await client.post(path + "/runs", **args))
    refused = await client.post(path + "/runs", headers=auth, json={"prompt": "next"})
    assert_error(refused, 429, "RATE_LIMITED")
    assert 1 <= int(refused.headers["retry-after"]) <= 60
    again = events(await client.post(path + "/runs", **args))
    assert again[0][1]["replayed"] and again[1][1]["delta"] == "完成"
    assert first[-2][1]["record_id"] == again[-2][1]["record_id"]
    assert first[-1][1]["usage"] == again[-1][1]["usage"]
    assert len(provider.inputs) == 3


async def test_quota_checkpoint_cost_scope_reset_and_admin_summary(client, app):
    a = await account(client, "alice")
    alice, bob = bearer(a), bearer(await account(client, "bob"))
    admin = await admin_account(client, app)
    uid = a["user"]["id"]
    admin_path = f"admin/users/{uid}/quota"
    app.state.settings.model_pricing_json = {
        "priced": ModelPrice(
            input=10,
            output=20,
        )
    }
    first = await session(client, alice, model_name="priced")
    other = await session(client, alice, model_name="priced")
    assert_error(
        await client.patch(admin_path, headers=bob, json={"daily_token_limit": 5}),
        403,
        "FORBIDDEN",
    )
    assert_error(
        await client.get("admin/usage/summary", headers=alice), 403, "FORBIDDEN"
    )
    assert (
        await client.patch(
            admin_path, headers=admin, json={"daily_cost_limit_usd": "0.0001"}
        )
    ).is_success
    entered = asyncio.Event()
    finish = asyncio.Event()

    class WaitAfterTwo(ScriptedProvider):
        async def stream(self, request):
            if len(self.inputs) == 2:
                entered.set()
                await finish.wait()
            async for frame in super().stream(request):
                yield frame

    app.state.agent_factory = factory(WaitAfterTwo())
    args = {
        "headers": {**alice, "Idempotency-Key": "priced-run"},
        "json": {"prompt": "test"},
    }
    task = asyncio.create_task(client.post(first + "/runs", **args))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        current = (await client.get("users/me/quota", headers=alice)).json()
        assert current["used_tokens"] == 10 and Decimal(
            str(current["estimated_cost_usd"])
        ) == Decimal("0.000140")
        assert current["remaining_cost_usd"] == 0
        assert_error(
            await client.post(other + "/runs", headers=alice, json={"prompt": "cost"}),
            429,
            "QUOTA_EXCEEDED",
        )
        assert (await client.get("users/me/quota", headers=bob)).json()[
            "used_tokens"
        ] == 0
    finally:
        finish.set()
        frames = events(await task)
    replayed = events(await client.post(first + "/runs", **args))
    assert replayed[0][1]["replayed"]
    rid = frames[0][1]["run_id"]
    trace = (await client.get(f"runs/{rid}/trace", headers=alice)).json()
    assert Decimal(str(trace["estimated_cost_usd"])) == Decimal("0.000210")
    summary = (await client.get("admin/usage/summary", headers=admin)).json()
    [item] = summary["items"]
    assert item["username"] == "alice"
    assert item["display_name"] == a["user"]["display_name"]
    assert (item["user_id"], item["model_name"], item["runs"], item["error_rate"]) == (
        uid,
        "priced",
        1,
        0,
    )
    assert item["total_tokens"] == 15 and Decimal(
        str(item["estimated_cost_usd"])
    ) == Decimal("0.000210")
    patch = await client.patch(
        admin_path, headers=admin, json={"daily_token_limit": 15}
    )
    assert Decimal(str(patch.json()["daily_cost_limit_usd"])) == Decimal("0.0001")
    await client.patch(admin_path, headers=admin, json={"daily_cost_limit_usd": None})
    assert_error(
        await client.post(other + "/runs", headers=alice, json={"prompt": "tokens"}),
        429,
        "QUOTA_EXCEEDED",
    )
    async with app.state.sessions.begin() as db:
        row = await db.scalar(select(RunTrace).where(RunTrace.run_id == rid))
        row.started_at = utc_now() - timedelta(days=1)
    current = (await client.get("users/me/quota", headers=alice)).json()
    assert current["remaining_tokens"] == 15 and current["remaining_cost_usd"] is None
    assert (await client.get("admin/usage/summary", headers=admin)).json()[
        "items"
    ] == []
    old = await client.get(
        "admin/usage/summary", params={"day": row.started_at.date()}, headers=admin
    )
    assert old.json()["items"] == [item]


async def test_admin_batch_quota_and_zero_null_admission(client, app):
    pair = await account(client, "alice")
    uid, alice = pair["user"]["id"], bearer(pair)
    admin = await admin_account(client, app)
    path = f"admin/users/{uid}/quota"
    settings = app.state.settings
    settings.default_user_daily_tokens = 12
    app.state.agent_factory = factory(ScriptedProvider())
    run = await session(client, alice) + "/runs"
    assert (
        events(await client.post(run, headers=alice, json={"prompt": "test"}))[-1][1][
            "status"
        ]
        == "completed"
    )

    assert_error(await client.get("admin/users", headers=alice), 403, "FORBIDDEN")
    assert "quota" not in (await client.get("users/me", headers=alice)).json()
    queries = []

    def capture(conn, cursor, statement, parameters, context, many):
        if "FROM user_quotas" in statement or "FROM run_traces" in statement:
            queries.append(statement)

    async with app.state.sessions() as db:
        engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        page = (await client.get("admin/users", headers=admin)).json()
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    assert len(queries) == 2 and all(" IN (" in sql for sql in queries)
    assert page["quota_defaults"]["daily_token_limit"] == 12
    quotas = {row["username"]: row["quota"] for row in page["items"]}
    assert (
        quotas["alice"]["remaining_tokens"] == 0
        and quotas["alice"]["used_tokens"] == 15
    )
    assert quotas["boss"]["remaining_tokens"] == 12 and not quotas["boss"]["is_custom"]

    unlimited = {"daily_token_limit": 0, "max_concurrent_runs": 3}
    await client.patch(path, headers=admin, json=unlimited)
    [row] = (await client.get("admin/users?q=alice", headers=admin)).json()["items"]
    assert row["quota"]["is_custom"] and row["quota"]["remaining_tokens"] is None
    assert row["quota"]["overrides"] == {**unlimited, "daily_cost_limit_usd": None}
    assert (
        events(await client.post(run, headers=alice, json={"prompt": "next"}))[-1][1][
            "status"
        ]
        == "completed"
    )
    restored = (
        await client.patch(
            path,
            headers=admin,
            json={"daily_token_limit": None, "max_concurrent_runs": None},
        )
    ).json()
    assert restored["daily_token_limit"] == 12 and not restored["is_custom"]
    assert_error(
        await client.post(run, headers=alice, json={"prompt": "more"}),
        429,
        "QUOTA_EXCEEDED",
    )
    settings.default_user_daily_tokens = 0
    own = (await client.get("users/me/quota", headers=alice)).json()
    assert own["remaining_tokens"] is None and not own["is_custom"]


async def test_cost_limit_requires_known_price_and_patch_validates(client, app):
    pair = await account(client)
    auth = bearer(pair)
    admin = await admin_account(client, app)
    endpoint = "admin/users/" + pair["user"]["id"] + "/quota"
    for bad in (
        {},
        {"daily_token_limit": -1},
        {"max_concurrent_runs": 256},
        {"daily_cost_limit_usd": "0.00001"},
    ):
        assert_error(
            await client.patch(endpoint, headers=admin, json=bad),
            400,
            "VALIDATION_ERROR",
        )
    assert_error(
        await client.patch(
            "admin/users/missing/quota", headers=admin, json={"daily_token_limit": None}
        ),
        404,
        "NOT_FOUND",
    )
    await client.patch(endpoint, headers=admin, json={"daily_cost_limit_usd": 1})
    path = await session(client, auth, model_name="unpriced")
    assert_error(
        await client.post(path + "/runs", headers=auth, json={"prompt": "test"}),
        503,
        "MODEL_PRICE_UNAVAILABLE",
    )


async def test_stalled_sse_reader_bounds_queue_and_drains_terminal_snapshot(caplog):
    bridge = RunEvents("slow", maxsize=3)
    for _ in range(1000):
        bridge.send("text_delta", delta="x")
    bridge.send("tool_end", tool_call_id="1")
    bridge.send("plan_update", turn=2)
    bridge.finish([("d1", {}), ("d2", {})], {"status": "failed"}, {"code": "failed"})
    assert bridge.queue.qsize() == 3
    async with asyncio.timeout(1):
        kinds = [chunk.partition("\n")[0] async for chunk in bridge.stream(30)]
    assert kinds == [
        "event: " + name
        for name in (
            "text_delta",
            "tool_end",
            "plan_update",
            "diagnosis_record",
            "diagnosis_record",
            "error",
            "run_end",
        )
    ]
    assert caplog.text.count("SSE buffer full") == 1

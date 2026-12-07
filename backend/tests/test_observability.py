import asyncio
import gzip
import io
import json
import logging
import os
import sqlite3
from contextlib import closing, contextmanager
from time import time
from uuid import uuid4

import pytest
from prometheus_client.parser import text_string_to_metric_families
from pydantic import SecretStr
from sqlalchemy.engine import make_url
from test_auth_and_isolation import account, bearer
from test_conversations import ScriptedProvider, events, factory, session
from test_rate_limit_and_quota import admin_account
from tuagent.telemetry.contracts import TelemetryError

from alembic import command
from app.core.config import ModelPrice
from app.core.logging import context
from app.services.metrics import TimedTelemetrySource


def test_observability_migration_round_trip(db_url, migration_config):
    command.upgrade(migration_config, "0003")
    with closing(sqlite3.connect(make_url(db_url).database)) as db:
        db.execute(
            "INSERT INTO users(id,username,email,display_name,password_hash) VALUES('u','a','a@local','a','fixture')"
        )
        db.execute("INSERT INTO sessions(id,user_id) VALUES('s','u')")
        db.execute(
            "INSERT INTO run_traces(run_id,session_id,user_id,model_name) VALUES('r','s','u','test')"
        )
        db.commit()
        for _ in range(2):
            command.upgrade(migration_config, "0004")
            assert db.execute(
                "SELECT request_id,trace_id FROM run_traces"
            ).fetchall() == [(None, None)]
            command.downgrade(migration_config, "0003")
            assert {"request_id", "trace_id"}.isdisjoint(
                row[1] for row in db.execute("PRAGMA table_info(run_traces)")
            )
            assert db.execute("SELECT run_id FROM run_traces").fetchall() == [("r",)]
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


async def test_default_no_disk_and_request_correlation(client, app, monkeypatch):
    output = io.StringIO()
    monkeypatch.setattr(logging.getLogger("app").handlers[0], "stream", output)
    user = await account(client)
    auth = bearer(user)
    path = await session(client, auth)
    root = app.state.settings.storage_dir / "traces"
    app.state.agent_factory = factory(ScriptedProvider())
    trace_id = uuid4().hex
    headers = {
        **auth,
        "X-Request-Id": "web-job-19",
        "traceparent": f"00-{trace_id}-0123456789abcdef-01",
    }
    response = await client.post(
        path + "/runs",
        json={"prompt": "password=sample-prompt-secret"},
        headers=headers,
    )
    rid = events(response)[0][1]["run_id"]
    assert response.headers["x-request-id"] == "web-job-19"
    trace = (await client.get(f"runs/{rid}/trace", headers=auth)).json()
    assert (trace["request_id"], trace["trace_id"]) == ("web-job-19", trace_id)
    for turn in trace["spans_json"]["turns"]:
        assert 0 <= turn["ttft_ms"] <= turn["model_duration_ms"]
    assert [t["stream_chunks"] for t in trace["spans_json"]["turns"]] == [1, 1, 2]
    assert not root.exists()
    assert (await client.get(f"runs/{rid}/replay", headers=auth)).status_code == 404
    assert context.get() is None
    raw = output.getvalue()
    assert (
        "sample-prompt-secret" not in raw
        and auth["Authorization"].split()[-1] not in raw
    )
    logs = [json.loads(line) for line in raw.splitlines() if line.startswith("{")]
    assert any(
        item["event"] == "run_finished"
        and item["run_id"] == rid
        and item["session_id"] == path.split("/")[-1]
        and item["trace_id"] == trace_id
        and item["request_id"] == "web-job-19"
        and item["user_id"] == user["user"]["id"]
        for item in logs
    )


async def test_record_redact_authorize_expire(client, app):
    settings = app.state.settings
    settings.enable_run_flight_recorder = True
    settings.llm_api_key = SecretStr("plain-configured-secret")
    user = await account(client)
    alice = bearer(user)
    bob = bearer(await account(client, "bob"))
    admin = await admin_account(client, app)
    path = await session(client, alice)
    jwt = alice["Authorization"].split()[-1]
    prompt = f'检查 F30002 Bearer {jwt} plain-configured-secret password="test word" mysql://db:dsn-secret@localhost/db'
    app.state.agent_factory = factory(ScriptedProvider())
    rid = events(
        await client.post(path + "/runs", json={"prompt": prompt}, headers=alice)
    )[0][1]["run_id"]
    url = f"runs/{rid}/replay"
    file = settings.storage_dir / "traces" / user["user"]["id"] / (rid + ".jsonl.gz")
    raw = gzip.decompress(file.read_bytes()).decode()
    assert all(
        secret not in raw
        for secret in (jwt, "plain-configured-secret", "test word", "dsn-secret")
    )
    recorded = [json.loads(line) for line in raw.splitlines()]
    assert [item["turn"] for item in recorded] == [1, 2, 3]
    assert all(
        item["run_id"] == rid and len(item["system_prompt_sha256"]) == 64
        for item in recorded
    )
    assert recorded[0]["request_messages"][0]["role"] == "user"
    assert "F30002" in recorded[0]["request_messages"][0]["content"]
    assert recorded[1]["request_messages"][-1]["role"] == "tool"
    assert recorded[-1]["reply_text"] == "完成"
    for headers in (alice, admin):
        response = await client.get(url, headers=headers)
        assert response.json() == {"run_id": rid, "turns": recorded}
        assert response.headers["cache-control"] == "no-store"
    assert (await client.get(url, headers=bob)).status_code == 404
    assert (await client.get(url)).status_code == 401
    recorder = app.state.flight_recorder
    with pytest.raises(ValueError):
        recorder._path("../external", rid)
    settings.enable_run_flight_recorder = False
    assert (await client.get(url, headers=admin)).status_code == 404
    settings.enable_run_flight_recorder = True
    expired = time() - 86400 * (settings.flight_recorder_retention_days + 1)
    os.utime(file, (expired, expired))
    assert (await client.get(url, headers=alice)).status_code == 404
    recorder.prune()
    assert not file.exists()


async def test_metrics_auth_gauge_counts_and_idempotency(client, app):
    settings = app.state.settings
    user = bearer(await account(client))
    admin = await admin_account(client, app)
    assert (await client.get("metrics")).status_code == 401
    assert (await client.get("metrics", headers=user)).status_code == 403
    assert (await client.get("metrics", headers=admin)).status_code == 200
    scrape = {"Authorization": "Bearer test-scrape-token"}
    assert (await client.get("metrics", headers=scrape)).status_code == 401
    settings.metrics_token = SecretStr("test-scrape-token")
    settings.model_pricing_json = {"priced": ModelPrice(input=10, output=20)}
    path = await session(client, user, model_name="priced")
    pending = ScriptedProvider(block=True)
    app.state.agent_factory = factory(pending)
    task = asyncio.create_task(
        client.post(path + "/runs", headers=user, json={"prompt": "wait"})
    )
    try:
        await asyncio.wait_for(pending.started.wait(), 3)
        assert (
            "tuagent_active_runs 1.0"
            in (await client.get("metrics", headers=scrape)).text
        )
    finally:
        app.state.runs.by_session[path.split("/")[-1]].abort()
        await task
    app.state.agent_factory = factory(ScriptedProvider())
    for _ in range(2):
        events(
            await client.post(
                path + "/runs",
                headers={**user, "Idempotency-Key": "one"},
                json={"prompt": "test"},
            )
        )
    response = await client.get("metrics", headers=scrape)
    assert response.status_code == 200 and response.headers["content-type"].startswith(
        "text/plain"
    )
    samples = [
        s
        for family in text_string_to_metric_families(response.text)
        for s in family.samples
    ]

    def value(name, **labels):
        return sum(
            s.value
            for s in samples
            if s.name == "tuagent_" + name and labels.items() <= s.labels.items()
        )

    assert value("active_runs") == 0
    assert value("runs_total", status="completed", model="priced") == 1
    assert value("runs_total", error_code="cancelled") == 1
    assert value("llm_ttft_seconds_count") == 3
    assert value("llm_turn_duration_seconds_count") == 4
    assert value("tool_duration_seconds_count", is_error="false") == 2
    assert value("tokens_total", direction="input") == 9
    assert value("tokens_total", direction="output") == 6
    assert value("estimated_cost_usd_total") == pytest.approx(0.000210)
    assert "test-scrape-token" not in response.text


def test_timed_telemetry_includes_failed_stream(app):
    class Reader:
        expected_source_sha256 = None

        def samples(self):
            yield 1
            raise TelemetryError("query_timeout", "simulated timeout")

    class Source:
        @contextmanager
        def read(self):
            yield Reader()

    metrics = app.state.metrics
    source = TimedTelemetrySource(Source(), metrics)
    with (
        pytest.raises(TelemetryError, match="simulated timeout"),
        source.read() as reader,
    ):
        list(reader.samples())
    sample = metrics.registry.get_sample_value
    assert sample("tuagent_telemetry_db_connect_seconds_count") == 1
    assert sample("tuagent_telemetry_query_seconds_count", {"op": "samples"}) == 1
    assert sample("tuagent_telemetry_query_timeouts_total") == 1


async def test_request_context_isolated_and_invalid_headers_replaced(client, app):
    alice, bob = await asyncio.gather(account(client, "alice"), account(client, "bob"))
    first, second = await asyncio.gather(
        session(client, bearer(alice)), session(client, bearer(bob))
    )
    app.state.agent_factory = lambda options, history: factory(ScriptedProvider())(
        options, history
    )
    trace_id = uuid4().hex
    valid = {
        **bearer(alice),
        "X-Request-Id": "request-a",
        "traceparent": f"00-{trace_id}-1111111111111111-00",
    }
    invalid = {
        **bearer(bob),
        "X-Request-Id": "unsafe id",
        "traceparent": f"00-{trace_id}-0000000000000000-01",
    }
    replies = await asyncio.gather(
        *(
            client.post(p + "/runs", headers=h, json={"prompt": "test"})
            for p, h in ((first, valid), (second, invalid))
        )
    )
    for i, (response, user) in enumerate(zip(replies, (alice, bob), strict=True)):
        rid = events(response)[0][1]["run_id"]
        trace = (await client.get(f"runs/{rid}/trace", headers=bearer(user))).json()
        assert trace["request_id"] == response.headers["x-request-id"]
        assert trace["trace_id"] == (trace_id if i == 0 else None)
    assert replies[0].headers["x-request-id"] == "request-a"
    assert replies[1].headers["x-request-id"].startswith("req_")

import asyncio
import json
import shutil
import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import update
from test_auth_and_isolation import account, bearer
from test_manuals import admin_headers, agent_for, pdf, ready, upload
from tuagent import ToolCall, ToolExecutor, ToolOutput
from tuagent.manual.contracts import SearchArgs
from tuagent.manual.vectors import VECTOR_FILENAME, OllamaEmbedder, VectorError

from app.models.tables import User
from app.services import manual_storage
from app.services.manual_jobs import ManualJobRunner
from app.services.manual_runtime import combined, index_dirs

ARGS = SearchArgs(query="原因", code="F30002", device_series="G120", limit=8)
SEARCH = ToolCall("search", "search_manual", ARGS.model_dump_json())


def test_combined_mixed_modes_are_independent_of_order():
    def receipt(source, mode, reason):
        ref = dict(
            sha256="a" * 64,
            document_number=source,
            edition="1",
            language="en",
            pdf_page=1,
        )
        hit = dict(reference=ref, applicability={})
        details = dict(
            status="ok",
            hits=[hit],
            requested_mode="rrf",
            actual_mode=mode,
            retrieval_mode=mode,
            fallback_reason=reason,
        )
        route = {
            "source": source,
            "is_error": False,
            "actual_mode": mode,
            "requested_mode": "rrf",
            "fallback_reason": reason,
        }
        return ToolOutput("{}", details={**details, "routes": [route]})

    vector = receipt("global", "rrf", None)
    rules = receipt("private", "hybrid_concepts", "embedding_timeout")
    for pair in ((vector, rules), (rules, vector)):
        output = combined(ARGS, pair)
        assert [x["reference"]["document_number"] for x in output.details["hits"]] == [
            x.details["routes"][0]["source"] for x in pair
        ]
        assert output.details["actual_mode"] == "mixed"
        assert json.loads(output.content)["fallback_reason"] == "embedding_timeout"
        assert {r["source"]: r["actual_mode"] for r in output.details["routes"]} == {
            "global": "rrf",
            "private": "hybrid_concepts",
        }


@pytest.fixture
def embedding(app, client, monkeypatch):
    settings = app.state.settings
    settings.ollama_base_url = "http://offline.invalid"
    settings.embedding_model = "fixture"
    state = SimpleNamespace(digest="a" * 64, error=None, batch_sizes=[])

    def request(self, endpoint, payload=None):
        state.timeout = self.timeout
        if state.error:
            raise VectorError(state.error, "offline")
        if endpoint == "tags":
            return {"models": [{"name": self.model, "digest": state.digest}]}
        state.batch_sizes.append(len(payload["input"]))
        return {"model": self.model, "embeddings": [[1.0, 0.0]] * len(payload["input"])}

    monkeypatch.setattr(OllamaEmbedder, "_request", request)
    app.state.manual_jobs = ManualJobRunner(settings, app.state.sessions)
    assert app.state.manual_jobs.embedder.timeout == 90
    return state


async def test_web_route_fallbacks(client, app, embedding):
    auth = bearer(await account(client))
    item = await ready(client, app, auth, await upload(client, auth, pdf()))
    owner = item["owner_id"]
    settings = app.state.settings

    async def check(expected, reason):
        result = await agent_for(app, owner, "private").tool_executor().execute(SEARCH)
        assert not result.is_error and result.details["hits"]
        (route,) = result.details["routes"]
        assert route["source"] == "private" and route["elapsed_ms"] >= 0
        assert route["requested_mode"] == (
            "rrf" if settings.ollama_base_url else "hybrid_concepts"
        )
        assert route["actual_mode"] == result.details["actual_mode"] == expected
        assert route["fallback_reason"] == result.details["fallback_reason"] == reason
        assert "ranking_diagnostics" not in result.content

    await check("rrf", None)
    assert embedding.timeout == 10
    for error in ("embedding_timeout", "embedding_unavailable"):
        embedding.error = error
        await check("hybrid_concepts", error)
    embedding.error = None
    embedding.digest = "b" * 64
    await check("hybrid_concepts", "embedding_model_mismatch")
    embedding.digest = "a" * 64
    await check("rrf", None)
    (path,) = index_dirs(settings, owner, "private")
    matrix = path / VECTOR_FILENAME
    old = matrix.read_bytes()
    await ready(
        client,
        app,
        auth,
        await upload(
            client, auth, pdf("Other"), document_number="Other", build_vectors="false"
        ),
    )
    assert not matrix.exists()
    await check("hybrid_concepts", "vector_cache_missing")
    matrix.write_bytes(old)
    await check("hybrid_concepts", "vector_corpus_mismatch")
    matrix.write_bytes(b"bad")
    await check("hybrid_concepts", "vector_cache_invalid")
    settings.ollama_base_url = ""
    await check("hybrid_concepts", None)


async def test_routes_include_empty_partial_and_failed_indexes(client, app, embedding):
    auth = bearer(await account(client))
    admin = await admin_headers(client, app)
    shared = await ready(
        client,
        app,
        admin,
        await upload(
            client, admin, pdf("Shared"), document_number="Shared", scope="global"
        ),
    )
    private = await ready(
        client, app, auth, await upload(client, auth, pdf(), build_vectors="false")
    )
    owner = private["owner_id"]
    settings = app.state.settings
    tools = agent_for(app, owner, "all").tool_executor()
    found = await tools.execute(SEARCH)
    assert found.details["actual_mode"] == "mixed"
    assert [
        (r["source"], r["actual_mode"], r["fallback_reason"])
        for r in found.details["routes"]
    ] == [
        ("global", "rrf", None),
        ("private", "hybrid_concepts", "vector_cache_missing"),
    ]
    absent = ToolCall(
        "absent",
        "search_manual",
        ARGS.model_copy(update={"code": "F99999"}).model_dump_json(),
    )
    missing = await tools.execute(absent)
    assert not missing.is_error and missing.details["status"] == "no_results"
    assert missing.details["actual_mode"] is None
    assert all(r["actual_mode"] is None for r in missing.details["routes"])
    shared_path, private_path = index_dirs(settings, owner, "all")
    assert shared["has_vectors"]
    (shared_path / "manuals.sqlite3").write_bytes(b"corrupt")
    partial = await tools.execute(SEARCH)
    assert not partial.is_error and partial.details["partial"]
    assert partial.details["routes"][0]["status"] == "index_read_error"
    assert {hit["reference"]["document_number"] for hit in partial.details["hits"]} == {
        "Private"
    }
    (private_path / "manuals.sqlite3").unlink()
    failure = await tools.execute(SEARCH)
    assert failure.is_error and [r["status"] for r in failure.details["routes"]] == [
        "index_read_error",
        "empty_index",
    ]
    (shared_path / "manuals.sqlite3").unlink()
    empty = await tools.execute(SEARCH)
    assert not empty.is_error and empty.details["status"] == "empty_index"
    assert empty.details["actual_mode"] is None


async def test_rebuild_failure_recovery_and_live_reads(client, app, embedding):
    auth = bearer(await account(client))
    item = await ready(client, app, auth, await upload(client, auth, pdf()))
    url = "manuals/" + item["id"]
    owner = item["owner_id"]
    tools = agent_for(app, owner, "private").tool_executor()
    runner = app.state.manual_jobs
    (index,) = index_dirs(app.state.settings, owner, "private")
    files = [index / "manuals.sqlite3", index / VECTOR_FILENAME]
    snapshot = [p.read_bytes() for p in files]
    assert (await tools.execute(SEARCH)).details["actual_mode"] == "rrf"
    entered, release = threading.Event(), threading.Event()
    builder = runner.vector_builder

    def interrupted(*args):
        entered.set()
        assert release.wait(10)
        raise VectorError("embedding_timeout", "timeout")

    runner.vector_builder = interrupted
    assert (await client.post(url + "/rebuild", headers=auth)).status_code == 202
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        current = (await client.get(url, headers=auth)).json()
        assert current["has_vectors"] and current["latest_job"]["status"] == "embedding"
        assert (await tools.execute(SEARCH)).details["actual_mode"] == "rrf"
    finally:
        release.set()
    await runner.shutdown()
    failed = (await client.get(url, headers=auth)).json()
    assert failed["latest_job"]["status"] == "failed"
    assert "embedding_timeout" in failed["latest_job"]["error_message"]
    assert failed["has_vectors"] and failed["indexed_entries_count"] == 1
    assert [p.read_bytes() for p in files] == snapshot
    assert (await tools.execute(SEARCH)).details["actual_mode"] == "rrf"
    runner.vector_builder = builder
    rules = await ready(
        client,
        app,
        auth,
        await client.post(url + "/rebuild?build_vectors=false", headers=auth),
    )
    assert not rules["has_vectors"] and not files[1].exists()
    assert (await tools.execute(SEARCH)).details[
        "fallback_reason"
    ] == "vector_cache_missing"
    restored = await ready(
        client, app, auth, await client.post(url + "/rebuild", headers=auth)
    )
    assert restored["has_vectors"] and not restored["error_message"]
    assert (await tools.execute(SEARCH)).details["actual_mode"] == "rrf"
    assert (await client.delete(url, headers=auth)).status_code == 204
    assert (await tools.execute(SEARCH)).details["status"] == "empty_index"
    assert not any(p.exists() for p in files)


async def test_private_revocation_and_baseline(client, app, embedding):
    admin = await admin_headers(client, app)
    users = [bearer(await account(client, n)) for n in ("first", "second")]
    shared = await ready(
        client,
        app,
        admin,
        await upload(
            client, admin, pdf("Shared"), scope="global", document_number="Shared"
        ),
    )
    items = [
        await ready(
            client,
            app,
            user,
            await upload(client, user, pdf(name), document_number=name),
        )
        for user, name in zip(users, ("First", "Second"), strict=True)
    ]
    owner = items[0]["owner_id"]
    settings = app.state.settings
    (shared_path,) = index_dirs(settings, owner, "global")
    shutil.copytree(shared_path, settings.default_manual_index_dir)
    for item in items:
        tools = agent_for(app, item["owner_id"], "all").tool_executor()
        result = await tools.execute(SEARCH)
        assert {h["reference"]["document_number"] for h in result.details["hits"]} == {
            "Shared",
            item["document_number"],
        }
        assert [r["source"] for r in result.details["routes"]] == ["global", "private"]
        assert all(r["actual_mode"] == "rrf" for r in result.details["routes"])
    private = agent_for(app, owner, "private").tool_executor()
    assert (await private.execute(SEARCH)).details["status"] == "ok"
    async with app.state.sessions.begin() as db:
        await db.execute(update(User).where(User.id == owner).values(role="guest"))
    for call in (
        SEARCH,
        ToolCall(
            "lookup",
            "lookup_drive_code",
            json.dumps(dict(code="F30002", device_series="G120")),
        ),
    ):
        denied = await private.execute(call)
        assert denied.is_error and denied.details["status"] == "access_revoked"
        assert "First" not in denied.content
    assert (
        await client.get("manuals/" + items[0]["id"], headers=users[0])
    ).status_code == 404
    assert (
        await client.delete("manuals/" + shared["id"], headers=admin)
    ).status_code == 204
    result = (
        await agent_for(app, items[1]["owner_id"], "global")
        .tool_executor()
        .execute(SEARCH)
    )
    assert result.details["routes"][0]["source"] == "baseline"
    assert result.details["actual_mode"] == "rrf"


async def test_switch_reads_and_rollback(client, app, embedding, monkeypatch):
    auth = bearer(await account(client))
    item = await ready(client, app, auth, await upload(client, auth, pdf()))
    owner = item["owner_id"]
    tools = agent_for(app, owner, "private").tool_executor()
    assert (await tools.execute(SEARCH)).details["actual_mode"] == "rrf"
    entered, release = threading.Event(), threading.Event()
    replace_file = manual_storage.replace_file

    def pause_matrix(source, target):
        if target.name == VECTOR_FILENAME:
            entered.set()
            assert release.wait(10)
            raise OSError("publication interrupted")
        replace_file(source, target)

    monkeypatch.setattr(manual_storage, "replace_file", pause_matrix)
    upload_result = await upload(
        client, auth, pdf("New", "A07910"), document_number="New"
    )
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        during = await tools.execute(SEARCH)
        assert during.details["actual_mode"] == "hybrid_concepts"
        assert during.details["fallback_reason"] == "vector_corpus_mismatch"
        assert {hit["code"] for hit in during.details["hits"]} == {"F30002"}
        staged = ToolCall(
            "new",
            "lookup_drive_code",
            json.dumps(dict(code="A07910", device_series="G120")),
        )
        assert (await tools.execute(staged)).is_error
    finally:
        release.set()
    await app.state.manual_jobs.shutdown()
    url = "manuals/" + upload_result.json()["manual_id"]
    failed = (await client.get(url, headers=auth)).json()
    assert failed["status"] == "failed" and not failed["has_vectors"]
    assert (await tools.execute(SEARCH)).details["actual_mode"] == "rrf"
    assert (await tools.execute(staged)).details["status"] == "not_found"


async def test_failed_build_without_matrix_or_valid_source(client, app, embedding):
    auth = bearer(await account(client))
    runner = app.state.manual_jobs
    builder = runner.vector_builder
    runner.vector_builder = lambda *args: None
    uploaded = await upload(client, auth, pdf())
    await runner.shutdown()
    url = "manuals/" + uploaded.json()["manual_id"]
    failed = (await client.get(url, headers=auth)).json()
    assert "vector_cache_missing" in failed["error_message"]
    assert not failed["has_vectors"] and not failed["indexed_entries_count"]
    runner.vector_builder = builder
    item = await ready(
        client, app, auth, await client.post(url + "/rebuild", headers=auth)
    )
    owner = item["owner_id"]
    tools = agent_for(app, owner, "private").tool_executor()
    await invalidate_manual(client, app, auth, item)
    assert (await tools.execute(SEARCH)).details["status"] == "access_revoked"


async def test_delete_while_embedding_discards_inflight_hit(
    client, app, embedding, monkeypatch
):
    auth = bearer(await account(client))
    item = await ready(client, app, auth, await upload(client, auth, pdf()))
    tools = agent_for(app, item["owner_id"], "private").tool_executor()
    entered, release = threading.Event(), threading.Event()
    embed = OllamaEmbedder.embed

    def blocked(self, texts):
        entered.set()
        assert release.wait(10)
        return embed(self, texts)

    monkeypatch.setattr(OllamaEmbedder, "embed", blocked)
    pending = asyncio.create_task(tools.execute(SEARCH))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        response = await client.delete("manuals/" + item["id"], headers=auth)
        assert response.status_code == 204
    finally:
        release.set()
    result = await pending
    assert result.is_error and result.details["status"] == "access_revoked"
    assert "hits" not in result.details and "Private" not in result.content


async def test_batched_index_covers_both_manuals(client, app, embedding):
    auth = bearer(await account(client))
    first = await ready(client, app, auth, await upload(client, auth, pdf()))
    embedding.batch_sizes.clear()
    second = await ready(
        client,
        app,
        auth,
        await upload(client, auth, pdf("Second"), document_number="Second"),
    )
    assert second["has_vectors"]
    assert len(embedding.batch_sizes) > 1 and max(embedding.batch_sizes) == 4
    tools = agent_for(app, first["owner_id"], "private").tool_executor()
    result = await tools.execute(SEARCH)
    assert result.details["actual_mode"] == "rrf"
    assert {hit["reference"]["document_number"] for hit in result.details["hits"]} == {
        "Private",
        "Second",
    }


@pytest.mark.parametrize("action", ["delete", "guest"])
async def test_all_rechecks_after_fast_private_route(
    client, app, embedding, monkeypatch, action
):
    admin = await admin_headers(client, app)
    auth = bearer(await account(client))
    await ready(
        client,
        app,
        admin,
        await upload(
            client, admin, pdf("Shared"), scope="global", document_number="Shared"
        ),
    )
    item = await ready(
        client, app, auth, await upload(client, auth, pdf(), build_vectors="false")
    )
    owner = item["owner_id"]
    tools = agent_for(app, owner, "all").tool_executor()
    private_done, shared_waiting, release = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    execute = ToolExecutor.execute

    async def paced(self, call):
        result = await execute(self, call)
        if self is not tools:
            if "Private" in result.content:
                # Wait for the entire fast branch, including any local checks.
                asyncio.current_task().add_done_callback(lambda _: private_done.set())
            else:
                shared_waiting.set()
                await release.wait()
        return result

    monkeypatch.setattr(ToolExecutor, "execute", paced)
    pending = asyncio.create_task(tools.execute(SEARCH))
    url = "manuals/" + item["id"]
    try:
        await asyncio.wait_for(
            asyncio.gather(private_done.wait(), shared_waiting.wait()), 5
        )
        assert not pending.done()
        if action == "delete":
            assert (await client.delete(url, headers=auth)).status_code == 204
        else:
            async with app.state.sessions.begin() as db:
                await db.execute(
                    update(User).where(User.id == owner).values(role="guest")
                )
        assert (await client.get(url, headers=auth)).status_code == 404
    finally:
        release.set()
    result = await pending
    assert not result.is_error and result.details["partial"]
    shared, private = result.details["routes"]
    assert shared["status"] == "ok" and shared["actual_mode"] == "rrf"
    assert private["status"] == "access_revoked" and private["hit_count"] == 0
    for page in (result.details, json.loads(result.content)):
        assert {hit["reference"]["document_number"] for hit in page["hits"]} == {
            "Shared"
        }
        assert "Private" not in json.dumps(page)


async def invalidate_manual(client, app, auth, item):
    (index,) = index_dirs(app.state.settings, item["owner_id"], "private")
    manual_storage.pdf_path(index.parent, item["id"]).unlink()
    url = "manuals/" + item["id"]
    assert (await client.post(url + "/rebuild", headers=auth)).status_code == 202
    await app.state.manual_jobs.shutdown()
    invalid = (await client.get(url, headers=auth)).json()
    assert invalid["status"] == "failed" and invalid["indexed_entries_count"] == 0
    assert not invalid["has_vectors"]


async def test_invalid_manual_keeps_other_search_hits(client, app, embedding):
    auth = bearer(await account(client))
    first = await ready(client, app, auth, await upload(client, auth, pdf()))
    await ready(
        client,
        app,
        auth,
        await upload(client, auth, pdf("Second"), document_number="Second"),
    )
    tools = agent_for(app, first["owner_id"], "private").tool_executor()
    lookup = ToolCall(
        "lookup", "lookup_drive_code", '{"code":"F30002","device_series":"G120"}'
    )
    assert (await tools.execute(lookup)).details["status"] == "ambiguous_version"
    before = (await tools.execute(SEARCH)).details["hits"]
    assert {hit["reference"]["document_number"] for hit in before} == {
        "Private",
        "Second",
    }
    await invalidate_manual(client, app, auth, first)
    result = await tools.execute(SEARCH)
    assert not result.is_error and result.details["status"] == "ok"
    for page in (result.details, json.loads(result.content)):
        assert page["partial"] and "Private" not in json.dumps(page)
        assert {hit["reference"]["document_number"] for hit in page["hits"]} == {
            "Second"
        }
    (route,) = result.details["routes"]
    assert route["status"] == "partial" and route["hit_count"] == len(
        result.details["hits"]
    )
    ambiguous = await tools.execute(lookup)
    for page in (ambiguous.details, json.loads(ambiguous.content)):
        assert page["status"] == "ambiguous_version" and page["partial"]
        assert page["candidate_count"] == 2 and "Private" not in json.dumps(page)
        (candidate,) = page["candidates"]
        assert candidate["reference"]["document_number"] == "Second"
    assert (
        await client.delete("manuals/" + first["id"], headers=auth)
    ).status_code == 204
    restored = await tools.execute(SEARCH)
    assert restored.details["status"] == "ok" and not restored.details.get("partial")
    assert (await tools.execute(lookup)).details["status"] == "ok"


async def test_invalid_manual_cannot_leave_one_sided_comparison(client, app, embedding):
    auth = bearer(await account(client))
    first = await ready(client, app, auth, await upload(client, auth, pdf()))
    await ready(
        client,
        app,
        auth,
        await upload(client, auth, pdf("Alarm", "A07910"), document_number="Alarm"),
    )
    call = ToolCall(
        "compare",
        "search_manual",
        json.dumps(
            dict(query="比较 F30002 和 A07910 原因", device_series="G120", limit=4)
        ),
    )
    executors = [
        agent_for(app, first["owner_id"], scope).tool_executor()
        for scope in ("private", "all")
    ]
    for tools in executors:
        result = await tools.execute(call)
        assert {hit["code"] for hit in result.details["hits"]} == {"F30002", "A07910"}
    await invalidate_manual(client, app, auth, first)
    for tools in executors:
        denied = await tools.execute(call)
        assert denied.is_error and denied.details["status"] == "access_revoked"
        assert "hits" not in denied.details and "Private" not in denied.content

import json
from types import SimpleNamespace

import pytest
from app.services.manual_runtime import combined, index_dirs
from test_auth_and_isolation import account, bearer
from test_manuals import admin_headers, agent_for, pdf, ready, upload

from tuagent import ToolCall, ToolOutput
from tuagent.manual.contracts import SearchArgs
from tuagent.manual.vectors import VECTOR_FILENAME, OllamaEmbedder, VectorError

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
        return ToolOutput(
            "{}",
            details={
                **details,
                "routes": [
                    dict(
                        source=source,
                        is_error=False,
                        **{k: v for k, v in details.items() if k != "hits"},
                    )
                ],
            },
        )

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
    state = SimpleNamespace(digest="a" * 64, error=None)

    def request(self, endpoint, payload=None):
        if state.error:
            raise VectorError(state.error, "offline")
        if endpoint == "tags":
            return {"models": [{"name": self.model, "digest": state.digest}]}
        return {"model": self.model, "embeddings": [[1.0, 0.0]] * len(payload["input"])}

    monkeypatch.setattr(OllamaEmbedder, "_request", request)
    app.state.manual_jobs.embedder = OllamaEmbedder(
        settings.ollama_base_url, settings.embedding_model
    )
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

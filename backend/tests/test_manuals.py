import asyncio
import io
import json
import shutil
import threading
from types import SimpleNamespace

from conftest import engineer_policy
from pydantic import SecretStr
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import update
from test_auth_and_isolation import account, assert_error, bearer
from tuagent.manual.parser import ManualImportError
from tuagent.messages import AssistantMessage, ToolCall, UserMessage

from app.models.tables import User
from app.services.agent_factory import RunOptions
from app.services.manual_runtime import index_dirs


def pdf(label="Private", code="F30002"):
    writer = PdfWriter()
    page = writer.add_blank_page(612, 792)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Courier"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    lines = [
        "4.2 List of faults and alarms",
        f"{code}   {label} fixture overvoltage",
        f"Cause    {label} motor voltage is high.",
        "Remedy   Check the sample supply.",
    ]
    stream.set_data(
        (
            "BT /F1 10 Tf 14 TL 40 720 Td "
            + " T* ".join(f"({line}) Tj" for line in lines)
            + " ET"
        ).encode()
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    dest = io.BytesIO()
    writer.write(dest)
    return dest.getvalue()


async def upload(client, auth, data, filename="manual.pdf", **form):
    fields = {
        "document_number": "Private",
        "edition": "2026",
        "device_series": "G120_SIM",
        "control_units": '["CU240E-2"]',
        "firmware_versions": "v1,v2",
        "page_start": "1",
        "page_end": "1",
        **form,
    }
    return await client.post(
        "manuals/upload",
        headers=auth,
        data=fields,
        files={"file": (filename, data, "application/pdf")},
    )


async def ready(client, app, auth, response):
    assert response.status_code == 202, response.text
    data = response.json()
    assert data["job"]["status"] == data["manual"]["status"] == "pending"
    await app.state.manual_jobs.shutdown()
    detail = (await client.get("manuals/" + data["manual_id"], headers=auth)).json()
    assert detail["status"] == "ready", detail
    assert detail["latest_job"]["progress_pct"] == 100
    return detail


async def admin_headers(client, app):
    auth = bearer(await account(client, "admin"))
    async with app.state.sessions.begin() as db:
        await db.execute(
            update(User).where(User.username == "admin").values(role="admin")
        )
    return auth


async def test_upload_download_range_and_permissions(client, app):
    auth = bearer(await account(client))
    other = bearer(await account(client, "second"))
    admin = await admin_headers(client, app)
    data = pdf()
    item = await ready(
        client, app, auth, await upload(client, auth, data, "../../outside.pdf")
    )
    assert item["file_name"] == "outside.pdf" and item["indexed_entries_count"] == 1
    assert (
        not item["has_vectors"]
        and "has_vectors=False" in item["latest_job"]["log_summary"]
    )
    path = (
        app.state.settings.storage_dir
        / "manuals/users"
        / item["owner_id"]
        / "pdfs"
        / (item["id"] + ".pdf")
    )
    assert path.read_bytes() == data
    url = "manuals/" + item["id"]
    file = await client.get(url + "/file", headers=auth)
    assert file.content == data and file.headers["content-type"] == "application/pdf"
    partial = await client.get(url + "/file", headers={**auth, "Range": "bytes=0-15"})
    assert partial.status_code == 206 and partial.content == data[:16]
    assert partial.headers["accept-ranges"] == "bytes"
    assert partial.headers["content-range"] == f"bytes 0-15/{len(data)}"
    invalid = await client.get(
        url + "/file", headers={**auth, "Range": "bytes=999999-"}
    )
    assert_error(invalid, 416, "HTTP_ERROR")
    for outsider in [other, admin]:
        for method, suffix in [
            ("GET", ""),
            ("GET", "/file"),
            ("GET", "/jobs"),
            ("POST", "/rebuild"),
            ("DELETE", ""),
        ]:
            assert_error(
                await client.request(method, url + suffix, headers=outsider),
                404,
                "NOT_FOUND",
            )
        assert (await client.get("manuals", headers=outsider)).json()["total"] == 0
    assert_error(await upload(client, auth, data, scope="global"), 403, "FORBIDDEN")
    public = await ready(
        client, app, admin, await upload(client, admin, data, scope="global")
    )
    public_url = "manuals/" + public["id"]
    for viewer in [auth, other]:
        assert (await client.get(public_url + "/file", headers=viewer)).content == data
        assert_error(await client.delete(public_url, headers=viewer), 403, "FORBIDDEN")
        assert_error(
            await client.post(public_url + "/rebuild", headers=viewer), 403, "FORBIDDEN"
        )
    filtered = (
        await client.get(
            "manuals?scope=private&device_series=G120_SIM&status=ready&q=outside&page_size=1",
            headers=auth,
        )
    ).json()
    assert (
        filtered["total"] == 1
        and filtered["items"][0]["latest_job"]["id"] == item["latest_job"]["id"]
    )
    await ready(client, app, auth, await client.post(url + "/rebuild", headers=auth))
    assert len((await client.get(url + "/jobs", headers=auth)).json()["items"]) == 2
    assert (
        await client.delete(url, headers=auth)
    ).status_code == 204 and not path.exists()
    assert (await client.delete(public_url, headers=admin)).status_code == 204


async def test_upload_validation_and_duplicate_race(client, app):
    auth = bearer(await account(client))
    data = pdf()
    for raw, name in [(b"%NOT-PDF", "x.pdf"), (data, "x.txt"), (b"", "empty.pdf")]:
        assert_error(await upload(client, auth, raw, name), 400, "VALIDATION_ERROR")
    app.state.settings.max_manual_upload_bytes = len(data) - 1
    assert_error(await upload(client, auth, data), 400, "VALIDATION_ERROR")
    app.state.settings.max_manual_upload_bytes = len(data)
    for invalid in [
        {"control_units": "[42]"},
        {"firmware_versions": ""},
        {"page_start": "2"},
        {"page_end": ""},
        {"page_start": "x"},
        {"edition": ""},
    ]:
        assert_error(
            await upload(client, auth, data, **invalid), 422, "MANUAL_IMPORT_INVALID"
        )
    posts = await asyncio.gather(upload(client, auth, data), upload(client, auth, data))
    assert sorted(r.status_code for r in posts) == [202, 409]
    assert_error(
        next(r for r in posts if r.status_code == 409), 409, "DUPLICATE_RESOURCE"
    )
    other = bearer(await account(client, "second"))
    await ready(client, app, other, await upload(client, other, data))
    assert not list(app.state.settings.storage_dir.rglob("*.part"))


async def test_import_progress_failure_and_retry(client, app):
    auth = bearer(await account(client))
    runner = app.state.manual_jobs
    original = runner.importer
    entered, release = threading.Event(), threading.Event()

    def fail(*args, **kwargs):
        entered.set()
        release.wait(5)
        raise ManualImportError("synthetic failure")

    runner.importer = fail
    response = await upload(client, auth, pdf())
    assert response.status_code == 202, response.text
    url = "manuals/" + response.json()["manual_id"]
    assert await asyncio.to_thread(entered.wait, 5)
    try:
        job = (await client.get(url + "/jobs", headers=auth)).json()["items"][0]
        assert (job["status"], job["progress_pct"]) == ("indexing", 60)
        assert_error(
            await client.post(url + "/rebuild", headers=auth), 409, "MANUAL_JOB_ACTIVE"
        )
    finally:
        release.set()
    await runner.shutdown()
    failed = (await client.get(url, headers=auth)).json()
    assert failed["status"] == failed["latest_job"]["status"] == "failed"
    assert (
        failed["error_message"]
        == failed["latest_job"]["error_message"]
        == "ManualImportError: synthetic failure"
    )
    runner.importer = original
    await ready(client, app, auth, await client.post(url + "/rebuild", headers=auth))


def agent_for(app, owner, scope, history=()):
    settings = app.state.settings
    settings.llm_api_key = SecretStr("offline-test")
    session = SimpleNamespace(
        manual_scope=scope,
        user_id=owner,
        model_name=None,
        default_source=None,
        default_window_mode="none",
        default_start_ms=None,
        default_end_ms=None,
        default_last_seconds=None,
    )
    options = RunOptions.resolve(session, None, settings, policy=engineer_policy(owner))
    return app.state.agent_factory(options, history)


async def test_union_search_receipts_and_delete(client, app):
    admin = await admin_headers(client, app)
    first, second = [bearer(await account(client, name)) for name in ("alice", "bob")]
    manuals = {}
    for name, scope, auth in [
        ("Shared", "global", admin),
        ("Alice", "private", first),
        ("Bob", "private", second),
    ]:
        manuals[name] = await ready(
            client,
            app,
            auth,
            await upload(client, auth, pdf(name), document_number=name, scope=scope),
        )
    owner = manuals["Alice"]["owner_id"]
    args = {"code": "F30002", "device_series": "G120_SIM"}
    search = ToolCall(
        "search", "search_manual", json.dumps({**args, "query": "原因", "limit": 8})
    )
    lookup = ToolCall(
        "lookup", "lookup_drive_code", json.dumps({**args, "document_number": "Alice"})
    )
    for scope, expected in [
        ("global", {"Shared"}),
        ("private", {"Alice"}),
        ("all", {"Alice", "Shared"}),
    ]:
        executor = agent_for(app, owner, scope).tool_executor()
        found = await executor.execute(search)
        assert {
            h["reference"]["document_number"] for h in found.details["hits"]
        } == expected
    ambiguous = await executor.execute(
        ToolCall("amb", "lookup_drive_code", json.dumps(args))
    )
    assert (
        ambiguous.details["status"] == "ambiguous_version"
        and ambiguous.details["candidate_count"] == 2
    )
    entry = await executor.execute(lookup)
    hit = next(
        h
        for h in found.details["hits"]
        if h["reference"]["document_number"] == "Alice" and h["kind"] == "cause"
    )
    history = [
        UserMessage("原因"),
        AssistantMessage(tool_calls=(search, lookup)),
        found,
        entry,
    ]
    from test_conversations import RECORD

    claim = {
        "code": "F30002",
        "document_number": "Alice",
        "edition": "2026",
        "pdf_page": 1,
        "applicability_status": hit["applicability"]["status"],
        "quote": hit["excerpt"],
        "assessment": "测试引用",
    }
    record = {**RECORD, "events": [], "manual_causes": [claim]}
    verifier = agent_for(app, owner, "all", history).tool_executor()
    checked = await verifier.execute(
        ToolCall("submit", "submit_diagnosis_record", json.dumps(record))
    )
    assert checked.details["status"] == "accepted", checked.content
    # A second edition in the same index must survive deletion.
    await ready(
        client,
        app,
        first,
        await upload(client, first, pdf("Other"), document_number="Other"),
    )
    assert (
        await client.delete("manuals/" + manuals["Alice"]["id"], headers=first)
    ).status_code == 204
    after = await executor.execute(search)
    assert {h["reference"]["document_number"] for h in after.details["hits"]} == {
        "Other",
        "Shared",
    }
    missing = await executor.execute(lookup)
    assert missing.details["status"] != "ok"
    await ready(
        client,
        app,
        first,
        await upload(client, first, pdf("Alarm", "A07910"), document_number="Alarm"),
    )
    compare = ToolCall(
        "compare",
        "search_manual",
        json.dumps(
            {
                "query": "比较 F30002 和 A07910 原因",
                "device_series": "G120_SIM",
                "limit": 4,
            }
        ),
    )
    comparison = await executor.execute(compare)
    assert {h["code"] for h in comparison.details["hits"]} == {"F30002", "A07910"}


async def test_identical_pdf_dedup_and_baseline(client, app):
    admin = await admin_headers(client, app)
    user = bearer(await account(client))
    data = pdf("Shared")
    shared = await ready(
        client, app, admin, await upload(client, admin, data, scope="global")
    )
    own = await ready(client, app, user, await upload(client, user, data))
    owner = own["owner_id"]
    current, private = index_dirs(app.state.settings, owner, "all")
    query = ToolCall(
        "lookup",
        "lookup_drive_code",
        json.dumps({"code": "F30002", "device_series": "G120_SIM"}),
    )
    search = ToolCall(
        "search",
        "search_manual",
        json.dumps({"query": "原因", "code": "F30002", "device_series": "G120_SIM"}),
    )
    all_tools = agent_for(app, owner, "all").tool_executor()
    assert (await all_tools.execute(query)).details["status"] == "ok"
    hits = (await all_tools.execute(search)).details["hits"]
    assert len(hits) == 1 and hits[0]["kind"] == "cause"
    baseline = app.state.settings.default_manual_index_dir
    shutil.copytree(current, baseline)
    assert (
        await client.delete("manuals/" + shared["id"], headers=admin)
    ).status_code == 204
    assert index_dirs(app.state.settings, owner, "all") == (baseline, private)
    assert index_dirs(app.state.settings, owner, "private") == (private,)


async def test_vector_progress_and_atomic_publication(client, app):
    auth = bearer(await account(client))
    runner = app.state.manual_jobs
    entered, release = threading.Event(), threading.Event()

    class Embedder:
        model = "offline"

        def digest(self):
            return "a" * 64

        def embed(self, texts):
            entered.set()
            release.wait(10)
            return [[1.0, 2.0] for _ in texts]

    runner.embedder = Embedder()
    post = await upload(client, auth, pdf())
    assert post.status_code == 202, post.text
    item = post.json()["manual"]
    url = "manuals/" + item["id"]
    assert await asyncio.to_thread(entered.wait, 8)
    try:
        job = (await client.get(url + "/jobs", headers=auth)).json()["items"][0]
        assert (job["status"], job["progress_pct"]) == ("embedding", 80)
        queued = await upload(client, auth, pdf("New"), document_number="New")
        assert queued.status_code == 202
        other_url = "manuals/" + queued.json()["manual_id"]
        assert (await client.get(other_url, headers=auth)).json()["latest_job"][
            "status"
        ] == "pending"
    finally:
        release.set()
    await runner.shutdown()
    assert (await client.get(url, headers=auth)).json()["has_vectors"]
    assert (await client.get(other_url, headers=auth)).json()["has_vectors"]
    directory = (
        app.state.settings.storage_dir / "manuals/users" / item["owner_id"] / "index"
    )
    files = [directory / "manuals.sqlite3", directory / "manual-vectors.npz"]
    previous = [p.read_bytes() for p in files]

    def broken(*args):
        raise ValueError("synthetic embedding failure")

    runner.vector_builder = broken
    rejected = await upload(client, auth, pdf("Failed"), document_number="Failed")
    assert rejected.status_code == 202
    await runner.shutdown()
    failed = (
        await client.get("manuals/" + rejected.json()["manual_id"], headers=auth)
    ).json()
    assert (
        failed["status"] == "failed" and "embedding failure" in failed["error_message"]
    )
    assert [p.read_bytes() for p in files] == previous
    # An unindexed failed upload must not invalidate other manuals' vectors.
    assert (
        await client.delete("manuals/" + failed["id"], headers=auth)
    ).status_code == 204
    assert [p.read_bytes() for p in files] == previous
    assert (await client.delete(url, headers=auth)).status_code == 204
    assert (
        not files[1].exists()
        and not (await client.get(other_url, headers=auth)).json()["has_vectors"]
    )

from uuid import uuid4

from conftest import engineer_policy
from sqlalchemy import select
from test_auth_and_isolation import account, assert_error, bearer
from test_conversations import session

from app.models.tables import RunTrace, Session, User
from app.services.agent_factory import RunOptions
from app.services.diagnosis_service import traces


async def test_new_defaults_persist_and_legacy_patch_still_works(client, app):
    pair = await account(client)
    auth = bearer(pair)
    path = await session(client, auth)
    data = (await client.get(path, headers=auth)).json()
    assert data["default_window_mode"] == "none"
    assert data["default_last_seconds"] is None
    assert data["default_start_ms"] is data["default_end_ms"] is None
    assert data["manual_scope"] == "all"
    async with app.state.sessions.begin() as db:
        saved = await db.get(Session, data["id"])
        assert saved.default_last_seconds is None
        options = RunOptions.resolve(saved, None, app.state.settings, policy=engineer_policy(saved.user_id))
        assert options.window.mode == "none" and options.source is None
        assert len(options.extra_index_dirs) == 1
        assert pair["user"]["id"] in str(options.extra_index_dirs[0])
        old = Session(user_id=pair["user"]["id"], manual_scope="private")
        db.add(old)
        await db.flush()
        old_id = old.id
    old_path = "sessions/" + old_id
    old_data = (await client.get(old_path, headers=auth)).json()
    assert old_data["default_window_mode"] == "last_seconds"
    assert old_data["default_last_seconds"] == 3600
    assert old_data["manual_scope"] == "private"
    patched = await client.patch(
        old_path, headers=auth, json={"default_last_seconds": 7200}
    )
    assert patched.json()["default_last_seconds"] == 7200
    for changes, mode, seconds in (
        ({"default_window_mode": "last_seconds"}, "last_seconds", 3600),
        ({"default_last_seconds": 120}, "last_seconds", 120),
        (
            {
                "default_window_mode": "range",
                "default_start_ms": 0,
                "default_end_ms": 3000,
            },
            "range",
            None,
        ),
        ({"default_window_mode": "none", "manual_scope": "global"}, "none", None),
    ):
        response = await client.patch(path, headers=auth, json=changes)
        assert response.status_code == 200, response.text
        assert response.json()["default_window_mode"] == mode
        assert response.json()["default_last_seconds"] == seconds
    other = bearer(await account(client, "other"))
    assert_error(
        await client.patch(path, headers=other, json={"manual_scope": "private"}),
        404,
        "NOT_FOUND",
    )


async def test_trace_filter_scopes_rows_count_usage_and_service_access(client, app):
    a, b = await account(client, "alice"), await account(client, "bob")
    auth, foreign = bearer(a), bearer(b)
    paths = [await session(client, headers) for headers in (auth, auth, foreign)]
    sids = [path.split("/")[1] for path in paths]
    async with app.state.sessions.begin() as db:
        for sid, uid, tokens in (
            (sids[0], a["user"]["id"], 3),
            (sids[0], a["user"]["id"], 6),
            (sids[1], a["user"]["id"], 30),
            (sids[2], b["user"]["id"], 300),
        ):
            db.add(
                RunTrace(
                    session_id=sid,
                    user_id=uid,
                    model_name="test",
                    input_tokens=tokens,
                    output_tokens=tokens * 2,
                    total_tokens=tokens * 3,
                )
            )
        # Administrator status must not bypass private trace ownership.
        bob = await db.scalar(select(User).where(User.id == b["user"]["id"]))
        bob.role = "admin"
    all_traces = (await client.get("traces", headers=auth)).json()
    assert all_traces["total"] == 3 and all_traces["usage"]["total_tokens"] == 117
    pages = []
    for page in (1, 2, 3):
        response = await client.get(
            "traces",
            headers=auth,
            params={"session_id": sids[0], "page_size": 1, "page": page},
        )
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["total"] == 2
        assert data["usage"] == {
            "input_tokens": 9,
            "output_tokens": 18,
            "total_tokens": 27,
        }
        assert all(row["session_id"] == sids[0] for row in data["items"])
        pages.extend(row["run_id"] for row in data["items"])
    assert len(set(pages)) == 2
    for headers, sid in ((auth, sids[2]), (foreign, sids[0]), (auth, str(uuid4()))):
        response = await client.get(
            "traces", headers=headers, params={"session_id": sid}
        )
        assert response.status_code == 200
        data = response.json()
        assert data["items"] == [] and data["total"] == 0
        assert data["usage"] == {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
        }
    async with app.state.sessions() as db:
        bob = await db.get(User, b["user"]["id"])
        direct = await traces(db, bob, 1, 20, session_id=sids[0])
        assert direct["items"] == [] and direct["total"] == 0
        assert direct["usage"]["total_tokens"] == 0
    assert_error(
        await client.get("traces", params={"session_id": sids[0]}), 401, "UNAUTHORIZED"
    )
    assert_error(
        await client.get("traces?session_id=", headers=auth), 400, "VALIDATION_ERROR"
    )


async def test_legacy_trace_statistics_remain_owner_only(client, app):
    owner = await account(client, devices=[])
    auth = bearer(owner)
    admin = bearer(await account(client, "manager", role="admin"))
    path = await session(client, auth)
    for spans in (None, [], {"turns": [{"turn": 1}]}):
        rid = str(uuid4())
        async with app.state.sessions.begin() as db:
            db.add(RunTrace(run_id=rid, user_id=owner["user"]["id"],
                            session_id=path.split("/")[1], model_name="legacy", spans_json=spans))
        url = f"runs/{rid}/trace"
        assert (await client.get(url, headers=auth)).json()["spans_json"] == spans
        assert_error(await client.get(url, headers=admin), 404, "NOT_FOUND")

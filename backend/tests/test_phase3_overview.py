from datetime import timedelta

from sqlalchemy import select
from test_auth_and_isolation import account, add_resources, assert_error, bearer
from tuagent.events import RunEvent
from tuagent.messages import AssistantMessage

from app.core.security import utc_now
from app.models.tables import RunTrace, User
from app.services.run_events import RunEvents


def test_assistant_text_fallback_once_per_turn():
    events = RunEvents("test")

    def observe(kind, turn, **fields):
        events.observe(RunEvent(kind, "test", 1, turn=turn, **fields))

    observe("text_delta", 1, delta="first")
    observe("message", 1, message=AssistantMessage("first"))
    observe("turn_start", 2)
    observe("message", 2, message=AssistantMessage("second"))
    observe("message", 3, message=AssistantMessage(""))
    assert events.queue.qsize() == 3
    assert '"delta": "first"' in events.queue.get_nowait()
    assert "event: turn_start" in events.queue.get_nowait()
    assert '"delta": "second"' in events.queue.get_nowait()


async def test_admin_overview(client, app):
    user = bearer(await account(client))
    admin = bearer(await account(client, "admin"))
    assert_error(await client.get("admin/overview"), 401, "UNAUTHORIZED")
    assert_error(await client.get("admin/overview", headers=user), 403, "FORBIDDEN")
    now = utc_now()
    async with app.state.sessions.begin() as db:
        owner = await db.scalar(select(User).where(User.username == "admin"))
        owner.role = "admin"
        session, _, _, trace = await add_resources(db, owner.id, ["private", "global"])
        trace.started_at = now - timedelta(days=1)
        trace.finished_at = trace.started_at + timedelta(seconds=1)
        trace.duration_ms, trace.total_tokens, trace.status = 1000, 25, "completed"
        db.add_all(
            [
                RunTrace(
                    session_id=session.id,
                    user_id=owner.id,
                    model_name="test",
                    started_at=now,
                    total_tokens=3,
                ),
                RunTrace(
                    session_id=session.id,
                    user_id=owner.id,
                    model_name="test",
                    started_at=now - timedelta(days=9),
                    total_tokens=999,
                ),
            ]
        )
    r = await client.get("admin/overview", headers=admin)
    assert r.status_code == 200, r.text
    data = r.json()
    assert [
        data[key]
        for key in ["user_count", "session_count", "diagnosis_count", "manual_count"]
    ] == [2, 1, 1, 2]
    recent = data["last_7_days"]
    assert (recent["run_count"], recent["total_tokens"], len(recent["daily"])) == (
        2,
        28,
        7,
    )
    assert recent["daily"][-2]["avg_duration_ms"] == 1000
    assert recent["daily"][-1]["avg_duration_ms"] is None

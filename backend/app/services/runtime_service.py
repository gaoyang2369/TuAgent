import asyncio
import logging
from dataclasses import dataclass, field, replace
from time import monotonic
from uuid import uuid4
from weakref import WeakValueDictionary

from tuagent.agent import Agent
from tuagent.loop import _can_continue
from tuagent.messages import RunResult, UserMessage
from tuagent.trace import TraceRecorder, compose_event_handlers

from app.core.errors import AppError, not_found
from app.core.security import utc_now
from app.models.tables import RunTrace, Session, User
from app.services import session_service
from app.services.agent_factory import RunOptions
from app.services.diagnosis_service import accepted_record
from app.services.ownership import require_owner
from app.services.run_events import RunEvents, token_usage

logger = logging.getLogger(__name__)


@dataclass
class ActiveRun:
    id: str
    session_id: str
    user: User
    agent: Agent
    events: RunEvents
    previous_count: int
    task: asyncio.Task | None = None
    abort_requested: bool = False
    started: float = field(default_factory=monotonic)

    def abort(self):
        self.abort_requested = True
        self.agent.abort()


class ActiveRunRegistry:
    """Lives on one ASGI event loop. Guards cover only short database operations."""

    def __init__(self):
        self.by_session = {}
        self.by_id = {}
        self._guards = WeakValueDictionary()

    def guard(self, sid):
        return self._guards.setdefault(sid, asyncio.Lock())

    def require_idle(self, sid):
        if sid in self.by_session:
            raise AppError(409, "SESSION_BUSY", "会话已有运行中的诊断任务")

    def add(self, run):
        self.by_session[run.session_id] = self.by_id[run.id] = run

    def release(self, run):
        del self.by_session[run.session_id], self.by_id[run.id]

    def abort_session(self, sid, uid):
        run = self.by_session.get(sid)
        if run is not None and run.user.id == uid:
            run.abort()

    async def shutdown(self):
        runs = list(self.by_id.values())
        for run in runs:
            run.abort()
        await asyncio.gather(*(run.task for run in runs))


async def start_run(db, user, sid, request, state):
    sid = session_service.session_key(sid)
    registry = state.runs
    async with registry.guard(sid):
        await db.commit()
        session = await session_service.active_session(db, user, sid)
        registry.require_idle(sid)
        history = session_service.db_messages_to_tuagent(
            await session_service.history(db, user, sid)
        )
        if request is None and not _can_continue(history):
            raise AppError(400, "VALIDATION_ERROR", "当前会话历史无法续跑")
        options = RunOptions.resolve(session, request, state.settings)
        agent = state.agent_factory(options, history)
        rid = str(uuid4())
        run = ActiveRun(rid, sid, user, agent, RunEvents(rid), len(history))
        now = utc_now()
        db.add(
            RunTrace(
                run_id=rid,
                user_id=user.id,
                session_id=sid,
                started_at=now,
                model_name=options.model_name,
                status="running",
            )
        )
        await db.commit()
        registry.add(run)
        run.events.send(
            "run_start",
            session_id=sid,
            started_at=now.isoformat(timespec="milliseconds") + "Z",
        )
        run.task = asyncio.create_task(
            execute(run, request, state), name=f"diagnosis-{rid}"
        )
        return run


async def abort_run(db, user, rid, registry):
    await require_owner(db, RunTrace, rid, user)
    run = registry.by_id.get(rid.lower())
    if run is None or run.user.id != user.id:
        raise not_found()
    run.abort()
    return {"run_id": rid, "status": "aborting"}


async def settle(run, result, trace, duration_ms, usage, sessions):
    messages = run.agent.history[run.previous_count :]
    async with sessions.begin() as db:
        session = await require_owner(db, Session, run.session_id, run.user)
        saved = await require_owner(db, RunTrace, run.id, run.user)
        rows = session_service.tuagent_messages_to_db(
            messages, session.id, run.id, run.previous_count + 1
        )
        db.add_all(rows)
        now = utc_now()
        if rows:
            session.last_message_at = now
        session.message_count = run.previous_count + len(rows)
        session.total_tokens += usage["total_tokens"]
        if (
            run.previous_count == 0
            and session.title == "新诊断会话"
            and messages
            and isinstance(messages[0], UserMessage)
        ):
            session.title = messages[0].content.strip()[:30] or session.title
        saved.status, saved.error_code = result.status, result.error_code
        saved.finished_at, saved.duration_ms = now, duration_ms
        saved.turns_count = result.turns
        saved.tool_calls_count = sum(
            len(turn["tools"]) for turn in trace.get("turns", [])
        )
        saved.spans_json = trace
        saved.input_tokens, saved.output_tokens = (
            usage["input_tokens"],
            usage["output_tokens"],
        )
        saved.total_tokens = usage["total_tokens"]
        records = [
            record
            for row in rows
            if (record := accepted_record(row, session, run.id)) is not None
        ]
        db.add_all(records)
        await db.flush()
        return [(record.id, record.record_json) for record in records]


async def execute(run, request, state):
    recorder = TraceRecorder()
    observe = compose_event_handlers(recorder, run.events.observe)

    def on_event(event):
        observe(replace(event, run_id=run.id))
        if event.kind == "run_start" and run.abort_requested:
            run.agent.abort()

    try:
        try:
            if request is None:
                result = await run.agent.continue_run(on_event=on_event)
            else:
                result = await run.agent.run(request.prompt, on_event=on_event)
        except Exception as exc:  # noqa: BLE001 -- providers can raise arbitrary exceptions.
            logger.error("Agent failed in run %s (%s)", run.id, type(exc).__name__)
            result = RunResult("failed", (), 0, error_code="agent_error")
        snapshots = recorder.runs()
        trace = snapshots[-1] if snapshots else {}
        duration = trace.get("duration_ms", (monotonic() - run.started) * 1000)
        usage = token_usage(result.usage)
        async with state.runs.guard(run.session_id):
            records = await settle(run, result, trace, duration, usage, state.sessions)
        for rid, record in records:
            run.events.send("diagnosis_record", record_id=rid, record=record)
        if result.status == "failed":
            run.events.send(
                "error", code=result.error_code or "AGENT_ERROR", message="诊断运行失败"
            )
        run.events.send(
            "run_end",
            status=result.status,
            error_code=result.error_code,
            duration_ms=duration,
            usage=usage,
            can_continue=_can_continue(run.agent.history),
        )
    except Exception as exc:  # noqa: BLE001 -- terminate the stream even on serialization errors.
        logger.error("Could not settle run %s (%s)", run.id, type(exc).__name__)
        try:
            async with state.sessions.begin() as db:
                saved = await require_owner(db, RunTrace, run.id, run.user)
                saved.status, saved.error_code, saved.finished_at = (
                    "failed",
                    "persistence_error",
                    utc_now(),
                )
        finally:
            run.events.send(
                "error", code="PERSISTENCE_ERROR", message="诊断运行结算失败"
            )
            run.events.send(
                "run_end",
                status="failed",
                error_code="persistence_error",
                duration_ms=(monotonic() - run.started) * 1000,
                usage=token_usage(None),
                can_continue=False,
            )
    finally:
        state.runs.release(run)
        run.events.queue.put_nowait(None)

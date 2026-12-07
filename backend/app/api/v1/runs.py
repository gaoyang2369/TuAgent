from typing import Annotated

from anyio import create_task_group
from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse

from app.core.deps import CurrentUser, Db
from app.schemas.conversations import RunInput
from app.services import runtime_service as runtime

router = APIRouter(tags=["runs"])
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]


class RunStream(StreamingResponse):
    media_type = "text/event-stream"

    def __init__(self, run, ping_seconds):
        self.run = run
        super().__init__(
            run.events.stream(ping_seconds),
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    async def __call__(self, scope, receive, send):
        try:
            # Listen even on ASGI 2.4: the model can be idle between heartbeats.
            async with create_task_group() as group:

                async def watch_disconnect():
                    await self.listen_for_disconnect(receive)
                    group.cancel_scope.cancel()

                group.start_soon(watch_disconnect)
                try:
                    await self.stream_response(send)
                finally:
                    group.cancel_scope.cancel()
        finally:
            # Settlement uses an independent task and database session.
            if self.run.task is not None and not self.run.task.done():
                self.run.abort()


@router.post("/sessions/{session_id}/runs", response_class=RunStream, status_code=200)
async def start(
    session_id: str,
    data: RunInput,
    db: Db,
    user: CurrentUser,
    request: Request,
    idempotency_key: IdempotencyKey = None,
):
    state = request.app.state
    run = await runtime.start_run(db, user, session_id, data, state, idempotency_key)
    return RunStream(run, state.settings.sse_ping_seconds)


@router.post(
    "/sessions/{session_id}/continue", response_class=RunStream, status_code=200
)
async def resume(
    session_id: str,
    db: Db,
    user: CurrentUser,
    request: Request,
    idempotency_key: IdempotencyKey = None,
):
    state = request.app.state
    run = await runtime.start_run(db, user, session_id, None, state, idempotency_key)
    return RunStream(run, state.settings.sse_ping_seconds)


@router.post("/runs/{run_id}/abort")
async def abort(run_id: str, db: Db, user: CurrentUser, request: Request):
    return await runtime.abort_run(db, user, run_id, request.app.state.runs)

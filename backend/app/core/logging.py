import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from tuagent.redaction import redact_text


@dataclass
class RequestContext:
    request_id: str
    trace_id: str | None
    user_id: str | None = None
    session_id: str | None = None
    run_id: str | None = None


context: ContextVar[RequestContext | None] = ContextVar("request_context", default=None)
logger = logging.getLogger(__name__)


class JsonFormatter(logging.Formatter):
    def format(self, record):
        ctx = context.get()
        # Format only server-supplied fields. Provider exceptions, SQL parameters,
        # access URLs and arbitrary log arguments can all contain credentials.
        data = {
            "timestamp": datetime.fromtimestamp(
                record.created, UTC
            ).isoformat(),
            "level": record.levelname,
            "event": getattr(record, "event", f"{record.name}.{record.funcName}"),
            "duration_ms": getattr(record, "duration_ms", None),
            "error_code": getattr(record, "error_code", None),
        }
        if data["event"] == "voice_upstream_error" and record.name == "app.services.voice_service":
            for key in ("status_code", "provider", "model", "service_origin"):
                data[key] = getattr(record, key)
        for key in ("request_id", "trace_id", "user_id", "session_id", "run_id"):
            data[key] = getattr(ctx, key, None)
        return json.dumps(data, ensure_ascii=False)


@contextmanager
def structured_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    previous = []
    for name in (
        "app",
        "tuagent",
        "httpx",
        "httpcore",
        "openai",
        "sqlalchemy",
        "uvicorn",
        "uvicorn.error",
        "uvicorn.access",
    ):
        target = logging.getLogger(name)
        previous.append((target, target.handlers, target.propagate, target.level))
        target.handlers = [handler]
        target.propagate = False
        target.setLevel(
            logging.INFO
            if name in {"app", "uvicorn", "uvicorn.access"}
            else logging.WARNING
        )
    try:
        yield
    finally:
        for target, handlers, propagate, level in previous:
            target.handlers, target.propagate = handlers, propagate
            target.setLevel(level)
        handler.close()


class RequestContextMiddleware:
    def __init__(self, app, settings):
        self.app = app
        self.secrets = settings.observation_secrets()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        rid = headers.get("x-request-id", "")
        if (
            not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", rid)
            or redact_text(rid, self.secrets) != rid
        ):
            rid = "req_" + uuid4().hex
        parent = re.fullmatch(
            r"00-([0-9a-f]{32})-([0-9a-f]{16})-[0-9a-f]{2}",
            headers.get("traceparent", ""),
        )
        trace_id = (
            parent[1] if parent and int(parent[1], 16) and int(parent[2], 16) else None
        )
        token = context.set(RequestContext(rid, trace_id))
        state = scope.setdefault("state", {})
        state["request_id"] = rid
        started = monotonic()

        async def send_response(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-Id"] = rid
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception:
            state["error_code"] = "INTERNAL_ERROR"
            raise
        finally:
            try:
                logger.info(
                    "http_request",
                    extra={
                        "event": "http_request",
                        "duration_ms": (monotonic() - started) * 1000,
                        "error_code": state.get("error_code"),
                    },
                )
            finally:
                context.reset(token)

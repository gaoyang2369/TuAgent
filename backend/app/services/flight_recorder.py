import asyncio
import gzip
import json
import logging
import os
from dataclasses import asdict
from threading import Lock
from time import time
from uuid import UUID

from tuagent.messages import AssistantMessage, UserMessage
from tuagent.redaction import redact_value

from app.core.errors import not_found
from app.models.tables import RunTrace
from app.services.ownership import require_owner
from app.services.permission_service import (
    get_access_policy,
    require_recorded_access,
    trace_access_stamp,
)


def _uuid(value):
    return str(UUID(value))


class FlightRecorder:
    def __init__(self, settings):
        self.settings = settings
        self.lock = Lock()

    def _path(self, uid, rid):
        root = self.settings.storage_dir.resolve()
        path = root / "traces" / _uuid(uid) / (_uuid(rid) + ".jsonl.gz")
        if path.resolve() != path:
            raise ValueError("Unsafe flight recorder path")
        return path

    def observer(self, uid, rid):
        if not self.settings.enable_run_flight_recorder:
            return None
        secrets = self.settings.observation_secrets()

        def append(exchange):
            entry = asdict(exchange)
            entry["run_id"] = rid
            for item, msg in zip(
                entry["request_messages"], exchange.request_messages, strict=True
            ):
                if isinstance(msg, UserMessage):
                    item["role"] = "user"
                elif isinstance(msg, AssistantMessage):
                    item["role"] = "assistant"
                else:
                    item["role"] = "tool"
            clean = redact_value(entry, secrets)
            data = gzip.compress(
                (json.dumps(clean, ensure_ascii=False) + "\n").encode()
            )
            with self.lock:
                path = self._path(uid, rid)
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                flags = (
                    os.O_WRONLY
                    | os.O_CREAT
                    | os.O_APPEND
                    | getattr(os, "O_NOFOLLOW", 0)
                )
                with os.fdopen(
                    os.open(path, flags | getattr(os, "O_BINARY", 0), 0o600), "ab"
                ) as f:
                    f.write(data)

        async def observe(exchange):
            await asyncio.to_thread(append, exchange)

        return observe

    def _expired(self, path):
        return (
            path.stat().st_mtime
            <= time() - self.settings.flight_recorder_retention_days * 86400
        )

    def prune(self):
        root = self.settings.storage_dir.resolve() / "traces"
        if root.resolve() != root:
            return
        with self.lock:
            for candidate in root.glob("*/*.jsonl.gz"):
                try:
                    path = self._path(
                        candidate.parent.name, candidate.name.removesuffix(".jsonl.gz")
                    )
                    if path == candidate and self._expired(path):
                        path.unlink(missing_ok=True)
                except (ValueError, FileNotFoundError):
                    continue

    async def maintain(self):
        while True:
            try:
                await asyncio.to_thread(self.prune)
            except OSError:
                logging.getLogger(__name__).warning("Trace retention sweep failed")
            await asyncio.sleep(3600)

    def _read(self, uid, rid):
        with self.lock:
            try:
                path = self._path(uid, rid)
                if self._expired(path):
                    raise not_found()
                with gzip.open(path, "rt", encoding="utf-8") as stream:
                    return [json.loads(line) for line in stream]
            except (ValueError, FileNotFoundError, EOFError, gzip.BadGzipFile):
                raise not_found() from None

    async def replay(self, db, user, rid):
        if not self.settings.enable_run_flight_recorder:
            raise not_found()
        if user.role == "admin":
            trace = await db.get(RunTrace, rid)
            if trace is None:
                raise not_found()
        else:
            trace = await require_owner(db, RunTrace, rid, user)
            policy = await get_access_policy(db, user)
            require_recorded_access(policy, trace_access_stamp(trace), raw=True)
        turns = await asyncio.to_thread(self._read, trace.user_id, trace.run_id)
        return {"run_id": trace.run_id, "turns": turns}

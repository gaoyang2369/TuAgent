"""Admission limits for one ASGI process. Reservations are atomic on its event loop."""

from collections import Counter, deque
from math import ceil
from time import monotonic
from typing import Protocol

from app.core.errors import AppError


class RateLimiterBackend(Protocol):
    async def acquire(self, user_id: str, run_id: str, user_limit: int) -> None: ...
    async def release(self, run_id: str, *, started: bool = True) -> None: ...


class RequestWindow:
    def __init__(self, rpm: int, *, clock=monotonic):
        self.rpm = rpm
        self.clock = clock
        self.starts: deque[tuple[float, str, str]] = deque()
        self.counts: Counter[str] = Counter()

    def _remove_start(self, user_id):
        self.counts[user_id] -= 1
        if not self.counts[user_id]:
            del self.counts[user_id]

    def record(self, user_id: str, request_id: str = ""):
        now = self.clock()
        while self.starts and self.starts[0][0] <= now - 60:
            _, owner, _ = self.starts.popleft()
            self._remove_start(owner)
        if self.counts[user_id] >= self.rpm:
            first = next(ts for ts, owner, _ in self.starts if owner == user_id)
            retry = max(1, ceil(first + 60 - now))
            raise AppError(
                429, "RATE_LIMITED", "请求过于频繁", headers={"Retry-After": str(retry)}
            )
        self.starts.append((now, user_id, request_id))
        self.counts[user_id] += 1


class MemoryRateLimiter(RequestWindow):
    def __init__(self, max_concurrent: int, rpm: int, *, clock=monotonic):
        super().__init__(rpm, clock=clock)
        self.max_concurrent = max_concurrent
        self.active: dict[str, str] = {}

    async def acquire(self, user_id: str, run_id: str, user_limit: int) -> None:
        if (
            len(self.active) >= self.max_concurrent
            or list(self.active.values()).count(user_id) >= user_limit
        ):
            raise AppError(
                429, "RATE_LIMITED", "诊断请求过于频繁", headers={"Retry-After": "1"}
            )
        self.record(user_id, run_id)
        self.active[run_id] = user_id

    async def release(self, run_id: str, *, started: bool = True) -> None:
        self.active.pop(run_id, None)
        if not started:
            for entry in self.starts:
                if entry[2] == run_id:
                    self.starts.remove(entry)
                    self._remove_start(entry[1])
                    break

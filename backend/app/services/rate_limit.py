"""Admission limits for one ASGI process. Reservations are atomic on its event loop."""

from collections import Counter, deque
from math import ceil
from time import monotonic
from typing import Protocol

from app.core.errors import AppError


class RateLimiterBackend(Protocol):
    async def acquire(self, user_id: str, run_id: str, user_limit: int) -> None: ...
    async def release(self, run_id: str, *, started: bool = True) -> None: ...


class MemoryRateLimiter:
    def __init__(self, max_concurrent: int, rpm: int, *, clock=monotonic):
        self.max_concurrent = max_concurrent
        self.rpm = rpm
        self.clock = clock
        self.active: dict[str, str] = {}
        self.starts: deque[tuple[float, str, str]] = deque()
        self.counts: Counter[str] = Counter()

    def _remove_start(self, user_id):
        self.counts[user_id] -= 1
        if not self.counts[user_id]:
            del self.counts[user_id]

    async def acquire(self, user_id: str, run_id: str, user_limit: int) -> None:
        now = self.clock()
        while self.starts and self.starts[0][0] <= now - 60:
            _, owner, _ = self.starts.popleft()
            self._remove_start(owner)
        if self.counts[user_id] >= self.rpm:
            first = next(ts for ts, owner, _ in self.starts if owner == user_id)
            retry = max(1, ceil(first + 60 - now))
        elif (
            len(self.active) >= self.max_concurrent
            or list(self.active.values()).count(user_id) >= user_limit
        ):
            retry = 1
        else:
            self.active[run_id] = user_id
            self.starts.append((now, user_id, run_id))
            self.counts[user_id] += 1
            return
        raise AppError(
            429, "RATE_LIMITED", "诊断请求过于频繁", headers={"Retry-After": str(retry)}
        )

    async def release(self, run_id: str, *, started: bool = True) -> None:
        self.active.pop(run_id, None)
        if not started:
            for entry in self.starts:
                if entry[2] == run_id:
                    self.starts.remove(entry)
                    self._remove_start(entry[1])
                    break

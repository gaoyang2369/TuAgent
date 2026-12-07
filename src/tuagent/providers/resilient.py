"""Retry transient provider failures only while the request is safe to replay."""

import asyncio
import math
import random
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from ..model import ModelEvent, ModelProvider, ModelReply, ModelRequest


def _retryable(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    if status is not None:
        return status == 429 or status in (500, 502, 503, 504)
    # Optional transports (openai/httpx) do not subclass built-in TimeoutError.
    return isinstance(exc, TimeoutError) or type(exc).__name__ in {
        "APITimeoutError",
        "ConnectTimeout",
        "ReadTimeout",
    }


def _retry_after(exc: Exception) -> float:
    headers = getattr(getattr(exc, "response", None), "headers", {})
    value = headers.get("retry-after") or headers.get("Retry-After")
    if value is None:
        return 0
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return 0
    return max(0, seconds) if math.isfinite(seconds) else 0


class ResilientModelProvider:
    def __init__(
        self,
        provider: ModelProvider,
        *,
        max_retries: int = 2,
        base_delay: float = 0.5,
        max_delay: float = 8,
        fallback_provider: ModelProvider | None = None,
        model_name: str | None = None,
        fallback_model_name: str | None = None,
    ):
        if type(max_retries) is not int or max_retries < 0:
            raise ValueError("max_retries must be a nonnegative integer")
        if not (0 <= base_delay <= max_delay and math.isfinite(max_delay)):
            raise ValueError("Expected finite 0 <= base_delay <= max_delay")
        self.provider = provider
        self.fallback_provider = fallback_provider
        self.model_name = model_name
        self.fallback_model_name = fallback_model_name
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay

    async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        provider = self.provider
        name = self.model_name
        ceiling = self.base_delay
        for attempt in range(self.max_retries + 2):
            emitted = False
            terminal = False
            try:
                stream = provider.stream(request)
                try:
                    async for event in stream:
                        emitted = True
                        if isinstance(event, ModelReply):
                            terminal = True
                            actual = (
                                event.model_name
                                or name
                                or getattr(provider, "model_name", None)
                            )
                            if actual:
                                event = replace(event, model_name=actual)
                        yield event
                finally:
                    close = getattr(stream, "aclose", None)
                    if close is not None:
                        await close()
                return
            except Exception as exc:
                if emitted and not terminal:
                    # EOF without a terminal reply maps to model_stream_incomplete.
                    return
                if terminal or not _retryable(exc):
                    raise
                if attempt < self.max_retries:
                    await asyncio.sleep(
                        max(_retry_after(exc), random.uniform(0, ceiling))
                    )
                    ceiling = min(self.max_delay, 2 * ceiling)
                elif attempt == self.max_retries and self.fallback_provider is not None:
                    provider = self.fallback_provider
                    name = self.fallback_model_name
                else:
                    raise

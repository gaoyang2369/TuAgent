from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, TypeAlias

from .context import ProjectionStats
from .messages import RunStatus
from .model import ModelMessage, ModelUsage

RunEventKind: TypeAlias = Literal[
    "run_start",
    "run_end",
    "turn_start",
    "turn_end",
    "message",
    "text_delta",
    "tool_start",
    "tool_end",
]


@dataclass(frozen=True, slots=True)
class RunEvent:
    """A read-only observation with sequence numbers starting at one per run."""

    kind: RunEventKind
    run_id: str
    sequence: int
    turn: int | None = None
    tool_call_id: str | None = None
    message: ModelMessage | None = None
    delta: str | None = None
    status: RunStatus | None = None
    error_code: str | None = None
    # Actual execution interval, independent of ordered tool-result delivery.
    tool_interval: tuple[float, float] | None = field(default=None, kw_only=True)
    usage: ModelUsage | None = None
    model_name: str | None = None
    ttft_ms: float | None = None
    model_duration_ms: float | None = None
    stream_chunks: int = 0
    projection: ProjectionStats | None = None


EventHandler: TypeAlias = Callable[[RunEvent], None]

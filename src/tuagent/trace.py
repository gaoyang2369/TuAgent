"""Monotonic event timings and per-run JSON Lines traces."""

import asyncio
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import monotonic
from typing import Any

from .context import ProjectionStats
from .events import EventHandler, RunEvent
from .messages import AssistantMessage
from .model import ModelUsage


def compose_event_handlers(*handlers: EventHandler | None) -> EventHandler:
    """Notify observers in order, isolating failures as Agent.run does."""

    def observe(event: RunEvent) -> None:
        for handler in handlers:
            if handler is not None:
                try:
                    handler(event)
                except (Exception, asyncio.CancelledError):
                    logging.getLogger(__name__).exception(
                        "Observer failed for %s", event.kind
                    )

    return observe


@dataclass(kw_only=True)
class _Span:
    start: float | None = None
    end: float | None = None
    duration_ms: float = 0.0
    status: str = "pending"
    error_code: str | None = None
    usage: ModelUsage | None = None

    def finish(self, event: RunEvent, now: float) -> None:
        self.end = now
        if self.start is not None:
            self.duration_ms = (now - self.start) * 1000
        self.status = event.status or ("failed" if event.error_code else "completed")
        self.error_code = event.error_code
        self.usage = event.usage


@dataclass(kw_only=True)
class _Tool(_Span):
    tool_call_id: str
    name: str


@dataclass(kw_only=True)
class _Turn(_Span):
    turn: int
    model_name: str | None = None
    ttft_ms: float | None = None
    model_duration_ms: float | None = None
    stream_chunks: int = 0
    projection: ProjectionStats | None = None
    tools: list[_Tool] = field(default_factory=list)


@dataclass(kw_only=True)
class _Run(_Span):
    run_id: str
    turns: list[_Turn] = field(default_factory=list)


class TraceRecorder:
    """Collect completed runs without storing prompts, tool arguments or replies."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._runs: list[_Run] = []
        self._active: dict[str, _Run] = {}
        self._tools: dict[str, dict[str, _Tool]] = {}

    def __call__(self, event: RunEvent) -> None:
        now = monotonic()
        key = event.run_id
        if event.kind == "run_start":
            self._active[key] = _Run(run_id=key, start=now)
            self._tools[key] = {}
            return
        run = self._active[key]
        if event.kind == "run_end":
            run.finish(event, now)
            self._runs.append(self._active.pop(key))
            del self._tools[key]
            if self.path is not None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(asdict(run), ensure_ascii=False) + "\n")
        elif event.kind == "turn_start" and event.turn is not None:
            run.turns.append(_Turn(turn=event.turn, start=now))
            self._tools[key].clear()
        elif event.kind == "turn_end":
            run.turns[-1].finish(event, now)
            turn = run.turns[-1]
            turn.model_name = event.model_name
            turn.ttft_ms = event.ttft_ms
            turn.model_duration_ms = event.model_duration_ms
            turn.stream_chunks = event.stream_chunks
            turn.projection = event.projection
        elif event.kind == "message" and isinstance(event.message, AssistantMessage):
            for call in event.message.tool_calls:
                tool = _Tool(tool_call_id=call.id, name=call.name)
                run.turns[-1].tools.append(tool)
                self._tools[key][call.id] = tool
        elif event.tool_call_id is not None and event.kind in (
            "tool_start",
            "tool_end",
        ):
            tool = self._tools[key][event.tool_call_id]
            if event.kind == "tool_start":
                tool.start = now
            else:
                if event.tool_interval is not None:
                    tool.start, now = event.tool_interval
                elif event.error_code in (
                    "not_started",
                    "run_timeout",
                    "tool_call_limit",
                    "repeated_tool_error",
                ):
                    tool.start = None
                tool.finish(event, now)

    def runs(self) -> list[dict[str, Any]]:
        """Return independent snapshots in completion order."""
        return [asdict(run) for run in self._runs]

    def summary(self) -> dict[str, Any]:
        tools: dict[str, dict[str, int]] = {}
        usage: ModelUsage | None = None
        for run in self._runs:
            if run.usage is not None:
                usage = usage + run.usage if usage else run.usage
            for turn in run.turns:
                for tool in turn.tools:
                    counts = tools.setdefault(
                        tool.name, {"calls": 0, "failures": 0, "timeouts": 0}
                    )
                    counts["calls"] += 1
                    counts["failures"] += int(tool.error_code is not None)
                    counts["timeouts"] += int(
                        tool.error_code in ("run_timeout", "tool_timeout")
                    )
        return {
            "runs": len(self._runs),
            "duration_ms": sum(run.duration_ms for run in self._runs),
            "turns": sum(len(run.turns) for run in self._runs),
            "tools": tools,
            "usage": asdict(usage) if usage is not None else None,
        }

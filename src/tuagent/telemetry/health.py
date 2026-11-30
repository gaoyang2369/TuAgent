"""Window-wide operating statistics and event counts from one read snapshot."""

import asyncio
import time
from collections.abc import Callable
from itertools import groupby
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator

from ..tools import ToolContext, ToolOutput, ToolRegistry
from .analytics import _SignalStats
from .contracts import (
    CodeField,
    EventArgs,
    NumericField,
    PERIOD_MS,
    TelemetryError,
    WindowArgs,
)
from .data import (
    Coverage,
    Window,
    beijing,
    load_metadata,
    sample_time,
    time_range,
    valid_value,
)
from .events import find_events
from .mysql import (
    MAX_WINDOW_ROWS,
    MySQLTelemetrySource,
    Row,
    TelemetryReader,
    TelemetrySource,
)
from .query import query_window
from .tools import MODEL_CONTENT_BYTES, _dump


_DEFAULT_SIGNALS: tuple[NumericField, ...] = (
    "dc_voltage",
    "speed_actual",
    "current_actual",
    "torque_actual",
    "motor_temp",
    "motor_load_rate",
    "inverter_temp",
    "air_intake_temp",
)
_STATES = ("RUNNING", "STOPPED", "FAULT")


class HealthSummaryArgs(WindowArgs):
    signals: list[NumericField] | None = Field(
        default=None, min_length=1, max_length=12
    )

    @model_validator(mode="after")
    def check_window_present(self) -> Self:
        self.require_window()
        return self


def _operating_stats(
    db: TelemetryReader,
    args: HealthSummaryArgs,
    window: Window,
    metadata: dict[str, Row],
    signals: tuple[NumericField, ...],
) -> Row:
    fields = ("status", *signals)
    coverage = Coverage(fields)
    stats = {name: _SignalStats() for name in signals}
    conversion = {}
    for name in signals:
        definition = metadata[name]
        if not definition["canonical_unit"]:
            raise TelemetryError("version_error", f"Missing canonical unit for {name}")
        conversion[name] = (
            float(definition["scale_factor"]),
            float(definition["offset_value"]),
        )
    counts = dict.fromkeys(_STATES, 0)
    durations = dict.fromkeys(_STATES, 0)
    previous_ms: int | None = None
    previous_state: str | None = None
    rows = db.samples(
        args.table_name, fields, window.available_start, window.available_end
    )
    for ms, group in groupby(rows, key=lambda row: int(row["timestamp"])):
        # Conflicting observations at one timestamp cannot establish a duration.
        states: set[str | None] = set()
        for row in group:
            if coverage.points >= MAX_WINDOW_ROWS:
                raise TelemetryError(
                    "window_row_limit", "Too many rows; shorten the window"
                )
            state = row["status"]
            valid_state = state in counts and valid_value(
                "status", state, metadata["status"]
            )
            states.add(state if valid_state else None)
            if valid_state:
                counts[state] += 1
            validity = {"status": valid_state}
            for name in signals:
                valid = valid_value(name, row[name], metadata[name])
                validity[name] = valid
                if valid:
                    scale, offset = conversion[name]
                    stats[name].add(float(row[name]) * scale + offset, row)
            coverage.add(ms, validity)
        state = states.pop() if len(states) == 1 else None
        if (
            state is not None
            and state == previous_state
            and previous_ms == ms - PERIOD_MS
        ):
            durations[state] += PERIOD_MS
        previous_ms, previous_state = ms, state

    total = sum(durations.values())
    breakdown: Row = {
        state: {
            "points": counts[state],
            "confirmed_duration_ms": durations[state],
            "duration_ratio": durations[state] / total if total else None,
        }
        for state in _STATES
    }
    breakdown.update(
        invalid_status_points=coverage.points - sum(counts.values()),
        total_confirmed_duration_ms=total,
    )
    signal_stats = {}
    for name, signal in stats.items():
        summary = signal.result(
            metadata[name]["canonical_unit"], coverage, {"min", "max", "mean"}
        )
        summary["latest"] = (
            {"value": signal.last[0], **sample_time(signal.last[1])}
            if signal.last
            else None
        )
        for metric in ("min", "max", "latest"):
            point = summary[metric]
            if point:
                point["ref"] = (
                    f"{args.table_name}/{args.profile_version}/point/{point['timestamp_ms']}/{point['id']}"
                )
        signal_stats[name] = summary
    return {
        "coverage": coverage.result(window),
        "status_breakdown": breakdown,
        "signal_stats": signal_stats,
    }


def _bounded_content(result: Row) -> str:
    content = _dump(result)
    if len(content.encode("utf-8")) <= MODEL_CONTENT_BYTES:
        return content
    view = {
        **result,
        "content_truncated": True,
        "follow_up": "Request fewer signals or shorter windows for omitted entries.",
    }
    # Keep aggregate counts and the leading codes even for a high-cardinality source.
    for key in ("fault_summary", "alarm_summary"):
        summary = result[key]
        view[key] = {**summary, "by_code": dict(list(summary["by_code"].items())[:10])}
    view["signal_stats"] = result["signal_stats"].copy()
    while True:
        content = _dump(view)
        if len(content.encode("utf-8")) <= MODEL_CONTENT_BYTES:
            return content
        if not view["signal_stats"]:
            return _dump(
                {
                    key: view[key]
                    for key in (
                        "status",
                        "source",
                        "requested_range",
                        "content_truncated",
                        "follow_up",
                    )
                }
            )
        view["signal_stats"].popitem()


def register_health_summary_tool(
    registry: ToolRegistry,
    *,
    source: TelemetrySource | None = None,
    env_file: Path | None = None,
    expected_source_sha256: str | None = None,
    clock_ms: Callable[[], int] | None = None,
) -> None:
    backend = source if source is not None else MySQLTelemetrySource(env_file=env_file)
    clock = clock_ms or (lambda: time.time_ns() // 1_000_000)

    def read(args: HealthSummaryArgs) -> ToolOutput:
        signals = tuple(dict.fromkeys(args.signals or _DEFAULT_SIGNALS))
        window = query_window(args, clock())
        try:
            with backend.read() as db:
                metadata, identity = load_metadata(
                    db,
                    args,
                    ("status", "fault_code", "alarm_code", *signals),
                    expected_source_sha256
                    or getattr(db, "expected_source_sha256", None),
                )
                result = _operating_stats(db, args, window, metadata, signals)
                result.update(
                    status="ok" if result["coverage"]["points"] else "no_coverage",
                    source=identity,
                    values_are="canonical",
                    read_at_ms=window.read_ms,
                    read_at_beijing=beijing(window.read_ms),
                    requested_range=time_range(window.start_ms, window.end_ms),
                )
                field: CodeField
                for key, field in (
                    ("fault_summary", "fault_code"),
                    ("alarm_summary", "alarm_code"),
                ):
                    event_args = EventArgs(
                        **args.model_dump(exclude={"signals"}), code_field=field
                    )
                    result[key] = find_events(
                        db, event_args, window, metadata[field], health_summary=True
                    )
        except TelemetryError as exc:
            error = {
                "status": exc.status,
                "message": str(exc),
                "table_name": args.table_name,
                "profile_version": args.profile_version,
            }
            return ToolOutput(_dump(error), details=error, is_error=True)
        return ToolOutput(_bounded_content(result), details=result)

    async def execute(args: HealthSummaryArgs, context: ToolContext) -> ToolOutput:
        return await asyncio.to_thread(read, args)

    registry.register(
        "summarize_device_health",
        "Summarize confirmed operating durations, alarms, faults and canonical signal "
        "statistics for a device window. Duration ratios use total confirmed duration.",
        HealthSummaryArgs,
        execute,
        read_only=True,
    )

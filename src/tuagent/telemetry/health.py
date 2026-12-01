"""Window-wide operating statistics and event counts from one read snapshot."""

import asyncio
import time
from collections.abc import Callable
from functools import partial
from itertools import groupby
from pathlib import Path
from typing import Self

from pydantic import Field, model_validator

from ..tools import ToolContext, ToolOutput, ToolRegistry
from .analytics import _SignalStats
from .contracts import (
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
from .events import _EventScan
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
_CORE_SIGNALS = ("dc_voltage", "speed_actual", "current_actual", "motor_temp")


class _HealthBuckets:
    """Bounded canonical aggregates; empty buckets stay null, never interpolated."""

    def __init__(self, window: Window, signals: tuple[NumericField, ...]) -> None:
        span = window.end_ms - window.start_ms
        nominal = next(
            width for limit, width in (
                (7200, 300), (43200, 1800), (129600, 3600),
                (345600, 10800), (604800, 21600),
            ) if span <= limit * 1000
        ) * 1000
        # Preserve the preferred widths when they produce 12..32 buckets.
        self.width = max((span + 31) // 32, min(nominal, max(1, span // 12)))
        self.start = window.start_ms
        count = (span + self.width - 1) // self.width
        if span < 12:
            # Tiny point windows still expose the same 12-bin chart contract.
            self.width, count = span / 12, 12
        self.stats = [{name: _SignalStats() for name in signals} for _ in range(count)]
        self.events = [
            {"label": beijing(start)[5:19 if self.width < 60000 else 16].replace("T", " "),
             "start_ms": start,
             "fault_triggers": 0, "alarm_triggers": 0}
            for start in (self.start + i * self.width for i in range(count))
        ]

    def add(self, name: str, value: float, row: Row) -> None:
        index = int((int(row["timestamp"]) - self.start) // self.width)
        self.stats[index][name].add(value, row)

    def trigger(self, key: str, ms: int) -> None:
        self.events[int((ms - self.start) // self.width)][key] += 1

    def trend(self, metadata: dict[str, Row]) -> Row:
        signals = {}
        for name in self.stats[0]:
            summaries = [bucket[name] for bucket in self.stats]
            signals[name] = {
                "unit": metadata[name]["canonical_unit"],
                "mean": [round(s.total / s.count, 2) if s.count else None for s in summaries],
                "min": [round(s.minimum[0], 2) if s.minimum else None for s in summaries],
                "max": [round(s.maximum[0], 2) if s.maximum else None for s in summaries],
            }
        return {
            "bucket_seconds": int(self.width // 1000) if self.width % 1000 == 0 else self.width / 1000,
            "labels": [b["label"] for b in self.events],
            "start_ms": [b["start_ms"] for b in self.events],
            "signals": signals,
        }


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
    fields = ("status", "fault_code", "alarm_code", *signals)
    coverage = Coverage(("status", *signals))
    stats = {name: _SignalStats() for name in signals}
    chart_signals = signals if len(signals) <= 4 else tuple(dict.fromkeys(
        (*[name for name in _CORE_SIGNALS if name in signals], *signals)
    ))[:4]
    buckets = _HealthBuckets(window, chart_signals)
    scans = {
        key: _EventScan(
            EventArgs(**args.model_dump(exclude={"signals"}), code_field=name),
            window, metadata[name], health_summary=True,
            on_trigger=partial(buckets.trigger, trigger_key),
        )
        for key, name, trigger_key in (
            ("fault_summary", "fault_code", "fault_triggers"),
            ("alarm_summary", "alarm_code", "alarm_triggers"),
        )
    }
    conversion = {}
    for name in signals:
        definition = metadata[name]
        if not definition["canonical_unit"]:
            raise TelemetryError("version_error", f"Missing canonical unit for {name}")
        conversion[name] = (
            float(definition["scale_factor"]),
            float(definition["offset_value"]),
        )
    if window.available_start < window.available_end:
        # One lookup locates the predecessor, one reconciles every duplicate at
        # that timestamp for both code fields. Neither reads the window body.
        code_fields = ("fault_code", "alarm_code")
        prior = next(iter(db.samples(
            args.table_name, code_fields, window.cutoff_ms, window.available_start,
            limit=1, newest_first=True,
        )), None)
        if prior is not None:
            prior_ms = int(prior["timestamp"])
            for row in db.samples(args.table_name, code_fields, prior_ms, prior_ms + 1):
                for scan in scans.values():
                    scan.add(row)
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
            for scan in scans.values():
                scan.add(row)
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
                    value = float(row[name]) * scale + offset
                    stats[name].add(value, row)
                    if name in chart_signals:
                        buckets.add(name, value, row)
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
        summary["ref"] = (
            f"{args.table_name}/{args.profile_version}/window/{window.start_ms}/{window.end_ms}"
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
        **{key: scan.result() for key, scan in scans.items()},
        "trend_buckets": buckets.trend(metadata),
        "event_buckets": buckets.events,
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
    # Chart detail is expendable before any primary statistical evidence.
    trend = result.get("trend_buckets", {})
    view["trend_buckets"] = {**trend, "signals": dict(trend.get("signals", {}))}
    while view["trend_buckets"]["signals"]:
        view["trend_buckets"]["signals"].popitem()
        if not view["trend_buckets"]["signals"]:
            break
        content = _dump(view)
        if len(content.encode("utf-8")) <= MODEL_CONTENT_BYTES:
            return content
    view.pop("trend_buckets", None)
    content = _dump(view)
    if len(content.encode("utf-8")) <= MODEL_CONTENT_BYTES:
        return content
    view.pop("event_buckets", None)
    content = _dump(view)
    if len(content.encode("utf-8")) <= MODEL_CONTENT_BYTES:
        return content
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

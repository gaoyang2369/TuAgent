import asyncio
import math
import time
from copy import deepcopy
from threading import Lock
from typing import get_args
from weakref import WeakKeyDictionary

from tuagent import ToolCall, ToolExecutor, ToolRegistry
from tuagent.telemetry.contracts import (
    PERIOD_MS,
    EventArgs,
    NumericField,
    TelemetryError,
)
from tuagent.telemetry.data import load_metadata, sample_time, time_range, valid_value
from tuagent.telemetry.events import find_events
from tuagent.telemetry.health import register_health_summary_tool
from tuagent.telemetry.mysql import FIELDS, MAX_WINDOW_ROWS
from tuagent.telemetry.query import query_window

from app.core.errors import AppError
from app.services import device_registry

NUMERIC = {*get_args(NumericField), "system_run_time"}
SERIES_FIELDS = NUMERIC | {
    "status",
    "fault_code",
    "alarm_code",
    "status_word",
    "control_word",
}


def source_list():
    return device_registry.source_list()


class MetadataCache:
    """Thread-safe TTL cache, isolated by source instance and dictionary identity.

    Only successful read-only dictionary results are cached. Weak source keys
    release entries when an application/source is retired; copies keep callers
    from changing another request's metadata.
    """

    def __init__(self, ttl_seconds=600.0, clock=time.monotonic):
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self.sources = WeakKeyDictionary()
        self.lock = Lock()

    def get(self, source, args):
        with self.lock:
            entries, source_lock = self.sources.setdefault(source, ({}, Lock()))
        key = (args.table_name, args.profile_version)
        with source_lock:
            cached = entries.get(key)
            if cached is not None and self.clock() < cached[0]:
                return deepcopy(cached[1])
            # Discard expired values even if the subsequent database read fails.
            entries.pop(key, None)
            with source.read() as db:
                fields, identity = definitions(db, args, (*FIELDS, "actual_solution"))
            value = {**identity, "fields": list(fields.values())}
            entries[key] = (self.clock() + self.ttl_seconds, deepcopy(value))
            return value


_metadata_cache = MetadataCache()


def error(status, message):
    if status in {"configuration_error", "read_error"}:
        return AppError(503, "TELEMETRY_UNAVAILABLE", "遥测库暂不可用")
    return AppError(400, "VALIDATION_ERROR", message)


async def read(operation, source, *args):
    try:
        return await asyncio.to_thread(operation, source, *args)
    except TelemetryError as exc:
        raise error(exc.status, str(exc)) from exc


def definitions(db, args, fields):
    return load_metadata(db, args, fields, getattr(db, "expected_source_sha256", None))


def metadata(source, args):
    return _metadata_cache.get(source, args)


def window_for(args):
    return query_window(args, time.time_ns() // 1_000_000)


class SampleWindow:
    """Read the chart and adjacent predecessor once for both SDK event scans."""

    def __init__(self, db, table, fields, window):
        self.db = db
        self.start = window.available_start
        self.prior = []
        self.rows = []
        start = max(window.cutoff_ms, self.start - PERIOD_MS)
        for row in db.samples(table, fields, start, window.available_end):
            if len(self.prior) + len(self.rows) >= MAX_WINDOW_ROWS:
                raise TelemetryError("window_row_limit", "请缩短遥测窗口")
            if int(row["timestamp"]) < self.start:
                self.prior.append(row)
            else:
                self.rows.append(row)

    def samples(
        self, table, fields, start_ms, end_ms, *, limit=None, newest_first=False
    ):
        # find_events asks for the latest predecessor, then streams from that timestamp.
        if newest_first:
            return self.prior[-1:]
        return (
            row
            for rows in (self.prior, self.rows)
            for row in rows
            if start_ms <= int(row["timestamp"]) < end_ms
        )

    def events(self, args, window, definition):
        reader = self
        if (
            not self.prior
            and self.rows
            and self.rows[0][args.code_field] not in (None, "0")
        ):
            # Distinguish unknown_sampling_gap from unknown_missing_predecessor.
            reader = self.db
        return find_events(reader, args, window, definition)


def events(source, args):
    window = window_for(args)
    with source.read() as db:
        fields, identity = definitions(db, args, (args.code_field,))
        samples = SampleWindow(db, args.table_name, (args.code_field,), window)
        result = samples.events(args, window, fields[args.code_field])
    return {
        **identity,
        **result,
        "requested_range": time_range(window.start_ms, window.end_ms),
    }


def downsample(points, fields, limit, markers):
    if len(points) <= limit:
        return points
    # Keep boundaries and numeric extrema first, then fill uniformly spaced positions.
    last = len(points) - 1
    keep = {0, last}
    for name in fields:
        if name not in NUMERIC:
            continue
        valid = [i for i, point in enumerate(points) if point[name] is not None]
        if valid:
            for extreme in (min, max):
                if len(keep) < limit:
                    keep.add(extreme(valid, key=lambda i: points[i][name]))
    trigger_ids = {marker["id"] for marker in markers}
    for i, point in enumerate(points):
        if len(keep) == limit:
            break
        if point["id"] in trigger_ids:
            keep.add(i)
    available = [i for i in range(1, last) if i not in keep]
    slots = limit - len(keep)
    keep.update(
        available[(2 * i + 1) * len(available) // (2 * slots)] for i in range(slots)
    )
    return [points[i] for i in sorted(keep)]


def series(source, args, fields, max_points):
    if (
        not 1 <= len(fields) <= 12
        or not set(fields) <= SERIES_FIELDS
        or len(set(fields)) != len(fields)
    ):
        raise AppError(
            400, "VALIDATION_ERROR", "fields 需包含 1 至 12 个不同的数值或状态字段"
        )
    window = window_for(args)
    codes = ("fault_code", "alarm_code")
    with source.read() as db:
        selected = tuple(dict.fromkeys((*fields, *codes)))
        meta, identity = definitions(db, args, selected)
        samples = SampleWindow(db, args.table_name, selected, window)
        points = []
        for row in samples.rows:
            point = sample_time(row)
            for name in fields:
                value = row[name]
                definition = meta[name]
                if not valid_value(name, value, definition):
                    value = None
                elif name in NUMERIC:
                    try:
                        value = float(value) * float(
                            definition["scale_factor"]
                        ) + float(definition["offset_value"])
                        if not math.isfinite(value):
                            value = None
                    except (ValueError, TypeError, OverflowError):
                        value = None
                point[name] = value
            points.append(point)
        markers = []
        truncated = False
        for field in codes:
            event_args = EventArgs(**args.model_dump(), code_field=field)
            report = samples.events(event_args, window, meta[field])
            truncated |= report["events_truncated"]
            markers.extend(
                {"code_field": field, "code": event["code"], **event["trigger"]}
                for event in report["events"]
                if event["trigger"]
            )
    return {
        **identity,
        "requested_range": time_range(window.start_ms, window.end_ms),
        "fields": [
            {"name": name, "unit": meta[name]["canonical_unit"]} for name in fields
        ],
        "downsampled": len(points) > max_points,
        "points": downsample(points, fields, max_points, markers),
        "fault_markers": sorted(markers, key=lambda item: item["timestamp_ms"]),
        "markers_truncated": truncated,
    }


async def health(source, args):
    registry = ToolRegistry()
    register_health_summary_tool(registry, source=source)
    result = await ToolExecutor(registry).execute(
        ToolCall(
            "health", "summarize_device_health", args.model_dump_json(exclude_none=True)
        )
    )
    if result.is_error:
        details = result.details or {}
        raise error(
            details.get("status", "read_error"), details.get("message", "读取失败")
        )
    return result.details

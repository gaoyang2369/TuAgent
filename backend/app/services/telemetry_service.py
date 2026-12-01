import asyncio
import math
import time
from contextlib import nullcontext
from copy import deepcopy
from threading import Lock
from typing import get_args
from weakref import WeakKeyDictionary

from tuagent import ToolCall, ToolExecutor, ToolRegistry
from tuagent.telemetry.contracts import (
    PERIOD_MS,
    RETENTION_MS,
    EventArgs,
    NumericField,
    SourceArgs,
    TelemetryError,
)
from tuagent.telemetry.data import (
    beijing,
    load_metadata,
    sample_time,
    time_range,
    valid_value,
)
from tuagent.telemetry.events import _EventScan, find_events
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
CODES = ("fault_code", "alarm_code")
SNAPSHOT_SIGNALS = (
    *get_args(NumericField),
    "control_word",
    "status_word",
    "system_run_time",
)
SNAPSHOT_FIELDS = ("status", *CODES, *SNAPSHOT_SIGNALS)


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

    def get(self, source, args, db=None):
        with self.lock:
            entries, source_lock = self.sources.setdefault(source, ({}, Lock()))
        key = (args.table_name, args.profile_version)
        with source_lock:
            cached = entries.get(key)
            if cached is not None and self.clock() < cached[0]:
                return deepcopy(cached[1])
            # Discard expired values even if the subsequent database read fails.
            entries.pop(key, None)
            with source.read() if db is None else nullcontext(db) as reader:
                fields, identity = definitions(reader, args, (*FIELDS, "actual_solution"))
            value = {**identity, "fields": list(fields.values())}
            entries[key] = (self.clock() + self.ttl_seconds, deepcopy(value))
            return value


_metadata_cache = MetadataCache()


class OverviewSummaryCache:
    """Cache only summaries; serialize refreshes before opening a read transaction."""

    def __init__(self, ttl_seconds=15.0, clock=time.monotonic):
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self.sources = WeakKeyDictionary()
        self.lock = Lock()

    def get(self, source, seconds):
        with self.lock:
            entries, source_lock = self.sources.setdefault(source, ({}, Lock()))
        with source_lock:
            now = self.clock()
            for key in list(entries):
                if now >= entries[key][0]:
                    del entries[key]
            cached = entries.get(seconds)
            summaries = deepcopy(cached[1]) if cached is not None else None
            result = _read_overview(source, seconds, summaries)
            # Publish only after all four devices and transaction exit succeed.
            if cached is None:
                entries[seconds] = (
                    self.clock() + self.ttl_seconds,
                    deepcopy([item["recent_summary"] for item in result["items"]]),
                )
            return result


_overview_summary_cache = OverviewSummaryCache()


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

    def __init__(self, db, table, fields, window, *, full_predecessor=False):
        self.db = db
        self.start = window.available_start
        self.prior = []
        self.rows = []
        start = max(window.cutoff_ms, self.start - PERIOD_MS)
        if full_predecessor:
            # Match find_events, including distant and duplicate predecessors,
            # without its per-field fallback that would rescan the window.
            start = self.start
            if self.start < window.available_end:
                prior = list(
                    db.samples(
                        table,
                        fields,
                        window.cutoff_ms,
                        self.start,
                        limit=1,
                        newest_first=True,
                    )
                )
                if prior:
                    start = int(prior[0]["timestamp"])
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


def scan_all(db, args, window, fields, *, health_summary=False):
    samples = SampleWindow(db, args.table_name, CODES, window, full_predecessor=True)
    scans = {
        name: _EventScan(
            args.model_copy(update={"code_field": name}),
            window,
            fields[name],
            health_summary=health_summary,
        )
        for name in CODES
    }
    for rows in (samples.prior, samples.rows):
        for row in rows:
            for scan in scans.values():
                scan.add(row)
    return {name: scan.result() for name, scan in scans.items()}


def all_events(source, args):
    window = window_for(args)
    with source.read() as db:
        fields, identity = definitions(db, args, CODES)
        reports = scan_all(db, args, window, fields)
    merged = [
        {**event, "code_field": name}
        for name, report in reports.items()
        for event in report["events"]
    ]
    merged.sort(
        key=lambda event: (event["trigger"] or event["first_observed"])["timestamp_ms"],
        reverse=True,
    )
    return {
        **identity,
        "code_field": "all",
        "requested_range": time_range(window.start_ms, window.end_ms),
        "fault_events": reports["fault_code"],
        "alarm_events": reports["alarm_code"],
        "events": merged,
        "events_truncated": any(
            report["events_truncated"] for report in reports.values()
        ),
    }


def snapshot_value(name, value, definition):
    if not valid_value(name, value, definition):
        return None
    if name in NUMERIC:
        try:
            value = float(value) * float(definition["scale_factor"]) + float(
                definition["offset_value"]
            )
            if not math.isfinite(value):
                return None
        except (ValueError, TypeError, OverflowError):
            return None
    return value


def recent_summary(db, device, seconds, read_ms, fields):
    args = EventArgs(table_name=device.table_name, last_seconds=seconds)
    window = query_window(args, read_ms)
    reports = scan_all(db, args, window, fields, health_summary=True)
    summary = {}
    for kind, name in zip(("fault", "alarm"), CODES):
        report = reports[name]
        latest = report["latest_confirmed_trigger"]
        summary[f"{kind}_trigger_count"] = report["new_trigger_count"]
        summary[f"latest_{kind}"] = (
            {
                "code": latest["code"],
                "timestamp_ms": latest["trigger"]["timestamp_ms"],
                "time_beijing": latest["trigger"]["time_beijing"],
            }
            if latest
            else None
        )
    return summary


def _read_overview(source, seconds, summaries):
    items = []
    with source.read() as db:
        read_ms = time.time_ns() // 1_000_000
        for index, device in enumerate(device_registry.DEVICES):
            dictionary = _metadata_cache.get(source, SourceArgs(table_name=device.table_name), db)
            fields = {field["field_name"]: field for field in dictionary["fields"]}
            rows = list(
                db.samples(
                    device.table_name,
                    SNAPSHOT_FIELDS,
                    max(0, read_ms - RETENTION_MS),
                    read_ms + 60_000,
                    limit=1,
                    newest_first=True,
                )
            )
            row = rows[0] if rows else {}
            timestamp = int(row["timestamp"]) if row else None
            lag = max(0, read_ms - timestamp) / 1000 if timestamp is not None else None
            values = {
                name: snapshot_value(name, row.get(name), fields[name])
                for name in SNAPSHOT_FIELDS
            }
            items.append(
                {
                    "table_name": device.table_name,
                    "device_id": device.device_id,
                    "display_name": device.display_name,
                    "model_series": device.model_series,
                    "online_status": (
                        "offline"
                        if lag is None or lag > 60
                        else "delayed"
                        if lag > 15
                        else "online"
                    ),
                    "lag_seconds": lag,
                    "latest_timestamp_ms": timestamp,
                    "latest_time_beijing": beijing(timestamp)
                    if timestamp is not None
                    else None,
                    **{name: values[name] for name in ("status", *CODES)},
                    "active_fault": values["fault_code"]
                    if values["fault_code"] != "0"
                    else None,
                    "active_alarm": values["alarm_code"]
                    if values["alarm_code"] != "0"
                    else None,
                    "signals": {name: values[name] for name in SNAPSHOT_SIGNALS},
                    "recent_summary": (
                        summaries[index]
                        if summaries is not None
                        else recent_summary(db, device, seconds, read_ms, fields)
                    ),
                }
            )
    return {
        "read_at_ms": read_ms,
        "read_at_beijing": beijing(read_ms),
        "summary_window_seconds": seconds,
        "items": items,
    }


def overview(source, summary_window_seconds=3600):
    if (
        type(summary_window_seconds) is not int
        or not 300 <= summary_window_seconds <= 86400
    ):
        raise AppError(400, "VALIDATION_ERROR", "摘要窗口需为 300 至 86400 秒的整数")
    return _overview_summary_cache.get(source, summary_window_seconds)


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

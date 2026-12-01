from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from decimal import Decimal
from threading import Barrier
from typing import get_args
from unittest.mock import Mock

import pytest
from test_auth_and_isolation import account, assert_error, bearer
from test_telemetry import MemoryTelemetry
from tuagent.telemetry import events as sdk_events
from tuagent.telemetry.contracts import (
    RETENTION_MS,
    EventArgs,
    NumericField,
    TelemetryError,
)
from tuagent.telemetry.data import beijing
from tuagent.telemetry.events import find_events
from tuagent.telemetry.query import query_window

from app.services import telemetry_service as service
from app.services.device_registry import DEVICES

NOW = 1796132875000
TABLE = DEVICES[0].table_name
EVENTS = f"telemetry/sources/{TABLE}/events"


def row(ms, fault="0", alarm="0", **values):
    return {
        **dict.fromkeys(get_args(NumericField), 10),
        "timestamp": str(ms),
        "id": ms,
        "status": "RUNNING",
        "fault_code": fault,
        "alarm_code": alarm,
        "control_word": "5247",
        "status_word": "567",
        "system_run_time": 100,
        **values,
    }


class MonitorTelemetry(MemoryTelemetry):
    def __init__(self):
        super().__init__()
        self.rows = {device.table_name: [] for device in DEVICES}
        self.calls = []
        self.reads = 0
        self.in_read = False
        self.fail_table = None
        self.fail_exit = False

    @contextmanager
    def read(self):
        self.reads += 1
        assert not self.in_read
        if self.failure:
            raise self.failure
        self.in_read = True
        try:
            yield self
            if self.fail_exit:
                raise TelemetryError("read_error", "transaction exit failed")
        finally:
            self.in_read = False

    def samples(
        self, table, fields, start_ms, end_ms, *, limit=None, newest_first=False
    ):
        assert self.in_read
        self.calls.append((table, fields, start_ms, end_ms, limit, newest_first))
        if table == self.fail_table and not newest_first:
            raise TelemetryError("read_error", "summary read failed")
        selected = sorted(
            (r for r in self.rows[table] if start_ms <= int(r["timestamp"]) < end_ms),
            key=lambda r: (int(r["timestamp"]), r["id"]),
            reverse=newest_first,
        )[:limit]
        return iter(
            {key: r[key] for key in ("timestamp", "id", *fields)} for r in selected
        )

    @property
    def scans(self):
        return [call for call in self.calls if not call[-1]]


@pytest.fixture
def monitor(monkeypatch):
    monkeypatch.setattr(service.time, "time_ns", lambda: NOW * 1_000_000)
    monkeypatch.setattr(
        service, "_overview_summary_cache", service.OverviewSummaryCache()
    )
    return MonitorTelemetry()


def test_overview_reuses_metadata_cache_in_the_snapshot_transaction(monitor, monkeypatch):
    clock = Mock(return_value=0)
    monkeypatch.setattr(service, "_metadata_cache", service.MetadataCache(clock=clock))
    metadata = Mock(wraps=monitor.metadata)
    monkeypatch.setattr(monitor, "metadata", metadata)
    first = service.overview(monitor)
    assert metadata.call_count == 4
    assert monitor.reads == 1
    second = service.overview(monitor)
    assert first == second
    assert metadata.call_count == 4
    assert monitor.reads == 2
    clock.return_value = 601
    service.overview(monitor)
    assert metadata.call_count == 8
    assert monitor.reads == 3


async def test_overview_auth_contract_and_four_device_snapshots(client, app, monitor):
    app.state.telemetry_source = monitor
    assert_error(await client.get("telemetry/overview"), 401, "UNAUTHORIZED")
    assert monitor.reads == 0
    monitor.rows[TABLE] = [
        row(NOW - 3000, air_intake_temp=Decimal(-200), dc_voltage=Decimal("20.5"))
    ]
    monitor.rows[DEVICES[1].table_name] = [row(NOW - 30_000, "F07011")]
    monitor.rows[DEVICES[2].table_name] = [row(NOW - 61_000, alarm="A07910")]
    response = await client.get(
        "telemetry/overview", headers=bearer(await account(client))
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["read_at_ms"] == NOW
    assert result["read_at_beijing"] == beijing(NOW)
    assert result["summary_window_seconds"] == 3600
    assert monitor.reads == 1
    assert len(result["items"]) == 4
    for device, item in zip(DEVICES, result["items"]):
        for key in ("table_name", "device_id", "display_name", "model_series"):
            assert item[key] == getattr(device, key)
        assert not any(word in str(item) for word in ("模拟", "仿真"))
        assert set(item["signals"]) == set(get_args(NumericField)) | {
            "control_word",
            "status_word",
            "system_run_time",
        }
    first, second, third, empty = result["items"]
    assert first["signals"]["air_intake_temp"] is None
    assert first["signals"]["dc_voltage"] == 42
    for name in get_args(NumericField):
        if name not in {"air_intake_temp", "dc_voltage"}:
            assert first["signals"][name] == 21
    assert first["signals"]["system_run_time"] == 201
    assert first["signals"]["control_word"] == "5247"
    assert first["signals"]["status_word"] == "567"
    assert first["status"] == "RUNNING"
    assert first["fault_code"] == first["alarm_code"] == "0"
    assert first["active_fault"] is first["active_alarm"] is None
    assert second["active_fault"] == "F07011"
    assert third["active_alarm"] == "A07910"
    assert [item["online_status"] for item in result["items"]] == [
        "online",
        "delayed",
        "offline",
        "offline",
    ]
    assert empty["latest_timestamp_ms"] is empty["latest_time_beijing"] is None
    assert empty["lag_seconds"] is empty["status"] is empty["active_fault"] is None
    assert all(value is None for value in empty["signals"].values())
    snapshots = [call for call in monitor.calls if call[1] == service.SNAPSHOT_FIELDS]
    assert len(snapshots) == 4
    assert all(
        call[2:] == (NOW - RETENTION_MS, NOW + 60_000, 1, True) for call in snapshots
    )
    assert len(monitor.scans) == 4
    assert all(call[1] == ("fault_code", "alarm_code") for call in monitor.scans)


@pytest.mark.parametrize(
    "lag_ms,status",
    [
        (-3000, "online"),
        (15_000, "online"),
        (15_001, "delayed"),
        (60_000, "delayed"),
        (60_001, "offline"),
    ],
)
def test_overview_online_boundaries(monitor, lag_ms, status):
    monitor.rows[TABLE] = [row(NOW - lag_ms)]
    item = service.overview(monitor)["items"][0]
    assert item["online_status"] == status
    assert item["lag_seconds"] == max(0, lag_ms) / 1000


@pytest.mark.parametrize(
    "value", [None, float("nan"), float("inf"), "invalid", "1e400"]
)
def test_overview_invalid_numeric_values(monitor, value):
    monitor.rows[TABLE] = [row(NOW - 3000, dc_voltage=value)]
    assert service.overview(monitor)["items"][0]["signals"]["dc_voltage"] is None


def test_overview_dictionary_invalid_values_and_overflow(monitor):
    original = monitor.metadata

    def metadata(table, profile):
        fields = original(table, profile)
        for field in fields:
            if field["field_name"] in {
                "dc_voltage",
                "fault_code",
                "alarm_code",
                "control_word",
            }:
                field["invalid_values"] = [10, "F07011", "A07910", "5247"]
            if field["field_name"] == "motor_temp":
                field["scale_factor"] = 1e308
        return fields

    monitor.metadata = metadata
    monitor.rows[TABLE] = [row(NOW - 3000, "F07011", "A07910")]
    item = service.overview(monitor)["items"][0]
    assert item["active_fault"] is item["active_alarm"] is None
    assert all(
        item["signals"][name] is None
        for name in ("dc_voltage", "control_word", "motor_temp")
    )


async def test_overview_validation_and_unavailable(client, app, monitor):
    app.state.telemetry_source = monitor
    auth = bearer(await account(client))
    for value in (299, 86401, "abc", "300.5", ""):
        assert_error(
            await client.get(
                "telemetry/overview",
                headers=auth,
                params={"summary_window_seconds": value},
            ),
            400,
            "VALIDATION_ERROR",
        )
    assert monitor.reads == 0
    for value in (300, 3600, 86400):
        response = await client.get(
            "telemetry/overview", headers=auth, params={"summary_window_seconds": value}
        )
        assert response.status_code == 200
        assert response.json()["summary_window_seconds"] == value
    for failure in ("configuration_error", "read_error"):
        monitor.failure = TelemetryError(failure, "private connection details")
        response = await client.get("telemetry/overview", headers=auth)
        assert_error(response, 503, "TELEMETRY_UNAVAILABLE")
        assert "private" not in response.text


def test_overview_summary_ttl_copy_window_source_and_fresh_snapshots(
    monitor, monkeypatch
):
    clock = Mock(return_value=0.0)
    cache = service.OverviewSummaryCache(clock=clock)
    monkeypatch.setattr(service, "_overview_summary_cache", cache)
    monitor.rows[TABLE] = [
        row(NOW - 9000),
        row(NOW - 6000, "F07011", "A07910"),
        row(NOW - 3000),
    ]
    first = service.overview(monitor)
    expected = {
        "fault_trigger_count": 1,
        "alarm_trigger_count": 1,
        "latest_fault": {
            "code": "F07011",
            "timestamp_ms": NOW - 6000,
            "time_beijing": beijing(NOW - 6000),
        },
        "latest_alarm": {
            "code": "A07910",
            "timestamp_ms": NOW - 6000,
            "time_beijing": beijing(NOW - 6000),
        },
    }
    assert first["items"][0]["recent_summary"] == expected
    first["items"][0]["recent_summary"]["latest_fault"]["code"] = "corrupt"
    monitor.rows[TABLE].append(row(NOW, "F30002", dc_voltage=55))
    for seconds in (5.0, 10.0, 14.999):
        clock.return_value = seconds
        current = service.overview(monitor)
        assert current["items"][0]["recent_summary"] == expected
        assert current["items"][0]["active_fault"] == "F30002"
        assert current["items"][0]["signals"]["dc_voltage"] == 111
        current["items"][0]["recent_summary"]["latest_alarm"]["code"] = "corrupt"
    assert len(monitor.scans) == 4
    clock.return_value = 15.0
    service.overview(monitor)
    assert len(monitor.scans) == 8
    service.overview(monitor, 300)
    assert len(monitor.scans) == 12
    other = MonitorTelemetry()
    assert (
        service.overview(other)["items"][0]["recent_summary"]["fault_trigger_count"]
        == 0
    )
    assert len(other.scans) == 4


@pytest.mark.parametrize("failure_kind", ["connect", "last_summary", "exit"])
def test_overview_failures_never_publish_or_serve_expired_summary(
    monitor, failure_kind
):
    clock = Mock(return_value=0.0)
    cache = service.OverviewSummaryCache(clock=clock)

    def fail(enabled):
        monitor.failure = (
            TelemetryError("read_error", "failed")
            if enabled and failure_kind == "connect"
            else None
        )
        monitor.fail_table = (
            DEVICES[-1].table_name
            if enabled and failure_kind == "last_summary"
            else None
        )
        monitor.fail_exit = enabled and failure_kind == "exit"

    fail(True)
    with pytest.raises(TelemetryError):
        cache.get(monitor, 3600)
    assert not cache.sources[monitor][0]
    fail(False)
    cache.get(monitor, 3600)
    clock.return_value = 15.0
    fail(True)
    for _ in range(2):
        with pytest.raises(TelemetryError):
            cache.get(monitor, 3600)
        assert not cache.sources[monitor][0]
    fail(False)
    before = len(monitor.scans)
    cache.get(monitor, 3600)
    assert len(monitor.scans) - before == 4


def test_overview_concurrent_requests_share_summary_but_read_each_snapshot(monitor):
    cache = service.OverviewSummaryCache()
    ready = Barrier(8)

    def get(_):
        ready.wait(timeout=5)
        return cache.get(monitor, 3600)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(get, range(8)))
    assert monitor.reads == 8
    assert len(monitor.scans) == 4
    assert (
        len([call for call in monitor.calls if call[1] == service.SNAPSHOT_FIELDS])
        == 32
    )
    assert all(result == results[0] for result in results)
    assert (
        results[0]["items"][0]["recent_summary"]
        is not results[1]["items"][0]["recent_summary"]
    )


async def test_all_events_auth_merge_target_and_single_field_compatibility(
    client, app, monitor
):
    app.state.telemetry_source = monitor
    monitor.rows[TABLE] = [
        row(NOW - 12_000),
        row(NOW - 9000, "F07011"),
        row(NOW - 6000, "F07011", "A07910"),
        row(NOW - 3000),
    ]
    params = {"start_ms": NOW - 12_000, "end_ms": NOW, "code_field": "all"}
    assert_error(await client.get(EVENTS, params=params), 401, "UNAUTHORIZED")
    auth = bearer(await account(client))
    response = await client.get(EVENTS, params=params, headers=auth)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["code_field"] == "all"
    assert not result["events_truncated"]
    assert [(e["code_field"], e["code"]) for e in result["events"]] == [
        ("alarm_code", "A07910"),
        ("fault_code", "F07011"),
    ]
    assert len(monitor.scans) == 1
    assert all(call[1] == ("fault_code", "alarm_code") for call in monitor.calls)
    for field, key in (("fault_code", "fault_events"), ("alarm_code", "alarm_events")):
        single = await client.get(
            EVENTS, params={**params, "code_field": field}, headers=auth
        )
        payload = single.json()
        assert all(payload[k] == v for k, v in result[key].items())
        assert "fault_events" not in payload and "alarm_events" not in payload
        assert "code_field" not in payload["events"][0]
        if field == "fault_code":
            default = await client.get(
                EVENTS,
                params={k: v for k, v in params.items() if k != "code_field"},
                headers=auth,
            )
            assert default.json() == payload
    target = await client.get(
        EVENTS, params={**params, "target_code": "A07910"}, headers=auth
    )
    assert target.json()["fault_events"]["events"] == []
    assert [event["code"] for event in target.json()["events"]] == ["A07910"]
    for extra in ({"target_code": "0"}, {"target_code": ""}, {"code_field": "invalid"}):
        assert_error(
            await client.get(EVENTS, params={**params, **extra}, headers=auth),
            400,
            "VALIDATION_ERROR",
        )
    monitor.failure = TelemetryError("read_error", "failed")
    assert_error(
        await client.get(EVENTS, params=params, headers=auth),
        503,
        "TELEMETRY_UNAVAILABLE",
    )


@pytest.mark.parametrize(
    "scenario",
    [
        "continued",
        "distant_prior",
        "missing_prior",
        "duplicate_prior",
        "duplicate_window",
        "code_change",
        "invalid",
        "gap",
        "empty",
        "retention",
        "future",
    ],
)
def test_all_events_matches_sdk_predecessor_and_boundary_semantics(monitor, scenario):
    start, end = NOW - 9000, NOW
    rows = [
        row(start - 3000, "F07011", "A07910"),
        row(start, "F07011", "A07910"),
        row(start + 3000, "F07011", "A07910"),
        row(start + 6000, "F07011", "A07910"),
    ]
    if scenario == "distant_prior":
        rows[0] = row(start - 12_000, "F07011", "A07910")
    elif scenario == "missing_prior":
        rows.pop(0)
    elif scenario == "duplicate_prior":
        rows.insert(1, row(start - 3000, id=1))
    elif scenario == "duplicate_window":
        rows.append(row(start + 3000, id=1))
    elif scenario == "code_change":
        rows[2] = row(start + 3000, "F30002", "A12345")
    elif scenario == "invalid":
        rows[1] = row(start, None, "")
    elif scenario == "gap":
        rows.pop(2)
    elif scenario == "empty":
        rows = []
    elif scenario == "retention":
        start, end = NOW - RETENTION_MS - 9000, NOW - RETENTION_MS + 9000
    elif scenario == "future":
        start, end = NOW + 3000, NOW + 9000
    monitor.rows[TABLE] = rows
    args = EventArgs(table_name=TABLE, start_ms=start, end_ms=end)
    result = service.all_events(monitor, args)
    assert len(monitor.scans) == 1
    assert monitor.scans[0][1] == ("fault_code", "alarm_code")
    window = query_window(args, NOW)
    with monitor.read() as db:
        fields, _ = service.definitions(db, args, service.CODES)
        for name, key in (
            ("fault_code", "fault_events"),
            ("alarm_code", "alarm_events"),
        ):
            expected = find_events(
                db, args.model_copy(update={"code_field": name}), window, fields[name]
            )
            assert result[key] == expected
    stamps = [
        (e["trigger"] or e["first_observed"])["timestamp_ms"] for e in result["events"]
    ]
    assert stamps == sorted(stamps, reverse=True)
    if scenario == "continued":
        for event in result["events"]:
            assert event["start_boundary"] == "continued_from_before_window"
            assert event["end_boundary"] == "window_open"
            assert event["trigger"] is None


def test_all_events_truncation_and_summary_counts_are_independent(monitor, monkeypatch):
    monkeypatch.setattr(sdk_events, "_EVENT_LIMIT", 1)
    monitor.rows[TABLE] = [
        row(
            NOW - 18_000 + i * 3000,
            "F07011" if i % 2 else "0",
            "A07910" if i % 2 else "0",
        )
        for i in range(6)
    ]
    args = EventArgs(table_name=TABLE, last_seconds=300)
    result = service.all_events(monitor, args)
    assert result["events_truncated"]
    assert (
        result["fault_events"]["event_count"]
        == result["alarm_events"]["event_count"]
        == 3
    )
    assert len(result["events"]) == 2
    summary = service.overview(monitor)["items"][0]["recent_summary"]
    assert summary["fault_trigger_count"] == summary["alarm_trigger_count"] == 3
    assert summary["latest_fault"]["timestamp_ms"] == NOW - 3000


def test_all_events_row_limit_includes_predecessor(monitor, monkeypatch):
    monkeypatch.setattr(service, "MAX_WINDOW_ROWS", 2)
    monitor.rows[TABLE] = [row(NOW - 9000), row(NOW - 6000), row(NOW - 3000)]
    args = EventArgs(table_name=TABLE, start_ms=NOW - 6000, end_ms=NOW)
    with pytest.raises(TelemetryError, match="缩短"):
        service.all_events(monitor, args)


def test_summary_does_not_count_continued_or_code_change_as_observed_trigger(monitor):
    start = NOW - 300_000
    monitor.rows[TABLE] = [
        row(start - 3000, "F07011", "A07910"),
        row(start, "F07011", "A07910"),
        row(start + 3000, "F30002", "A12345"),
    ]
    summary = service.overview(monitor, 300)["items"][0]["recent_summary"]
    assert summary == {
        "fault_trigger_count": 0,
        "alarm_trigger_count": 0,
        "latest_fault": None,
        "latest_alarm": None,
    }

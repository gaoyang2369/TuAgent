import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import get_args
from unittest.mock import Mock

import pytest
from test_auth_and_isolation import account, assert_error, bearer
from tuagent.telemetry.contracts import SourceArgs, TableName, TelemetryError
from tuagent.telemetry.mysql import FIELDS

from app.services import telemetry_service
from app.services.device_registry import device_aliases

SOURCE = "telemetry/sources/sim_normal"


class MemoryTelemetry:
    def __init__(self):
        self.base = time.time_ns() // 1_000_000 - 120_000
        self.failure = None

    @contextmanager
    def read(self):
        if self.failure:
            raise self.failure
        yield self

    def metadata(self, table, profile):
        return [
            {
                "field_name": name,
                "description": "测试字段",
                "canonical_unit": "V" if name == "dc_voltage" else "units",
                "scale_factor": 2,
                "offset_value": 1,
                "source_sha256": "a" * 64,
                "verification_status": "verified_simulator",
                "invalid_values": "[null]",
                "value_conventions": "{}",
            }
            for name in (*FIELDS, "actual_solution")
        ]

    def samples(
        self, table, fields, start_ms, end_ms, *, limit=None, newest_first=False
    ):
        rows = []
        for i in range(40):
            ts = self.base + 3000 * i
            if start_ms <= ts < end_ms:
                values = {
                    **dict.fromkeys(fields, i),
                    "status": "RUNNING",
                    "dc_voltage": 999 if i == 19 else i,
                    "alarm_code": "A07910" if i == 30 else "0",
                    "fault_code": "F30002" if i == 19 else "0",
                }
                rows.append(
                    {
                        "timestamp": str(ts),
                        "id": i + 1,
                        **{key: values[key] for key in fields},
                    }
                )
        if newest_first:
            rows.reverse()
        return iter(rows[:limit])


@pytest.fixture
def source(app):
    app.state.telemetry_source = MemoryTelemetry()
    return app.state.telemetry_source


async def test_telemetry_window(client, source):
    auth = bearer(await account(client))

    async def get(path, **params):
        response = await client.get(path, headers=auth, params=params)
        assert response.status_code == 200, response.text
        return response.json()

    items = (await get("telemetry/sources"))["items"]
    assert len(items) == 4
    assert [row["table_name"] for row in items] == list(get_args(TableName))
    for i, row in enumerate(items, 1):
        assert row == {
            "table_name": get_args(TableName)[i - 1],
            "device_id": f"DEV-{i:02d}",
            "display_name": f"{i}# 变频电机",
            "description": f"{i}# 变频电机",
            "model_series": "SINAMICS G120",
            "profile_version": "g120_sim_v1",
        }
        assert device_aliases()[row["table_name"]] == row["display_name"]
        for field in ("display_name", "description", "model_series"):
            assert not any(
                word in row[field]
                for word in ("sim_", "F30002", "堵转", "过压", "过温", "正常")
            )
    meta = await get(SOURCE + "/metadata")
    assert (
        next(f for f in meta["fields"] if f["field_name"] == "dc_voltage")[
            "canonical_unit"
        ]
        == "V"
    )
    window = {"start_ms": source.base, "end_ms": source.base + 120_000}
    data = await get(
        SOURCE + "/series", **window, fields="dc_voltage,status", max_points=10
    )
    assert data["downsampled"] and len(data["points"]) == 10
    assert max(p["dc_voltage"] for p in data["points"]) == 1999
    assert data["points"][0]["dc_voltage"] == 1 and data["points"][-1][
        "time_beijing"
    ].endswith("+08:00")
    assert [(m["code"], m["id"]) for m in data["fault_markers"]] == [
        ("F30002", 20),
        ("A07910", 31),
    ]
    events = await get(
        SOURCE + "/events", **window, code_field="alarm_code", target_code="A07910"
    )
    assert (
        events["new_trigger_count"] == 1 and events["events"][0]["trigger"]["id"] == 31
    )
    health = await get(SOURCE + "/health", last_seconds=180)
    assert health["status_breakdown"]["RUNNING"]["points"] == 40
    assert (
        health["fault_summary"]["new_trigger_count"]
        == health["alarm_summary"]["new_trigger_count"]
        == 1
    )
    assert health["signal_stats"]["dc_voltage"]["max"]["value"] == 1999


async def test_invalid_telemetry_and_errors(client, source):
    auth = bearer(await account(client))
    for path in [
        "telemetry/sources",
        *(
            SOURCE + "/" + tail
            for tail in ["metadata", "series?fields=status", "events", "health"]
        ),
    ]:
        assert_error(await client.get(path), 401, "UNAUTHORIZED")
    for path in [
        "telemetry/sources/other/metadata",
        SOURCE + "/metadata?profile_version=bad",
        SOURCE + "/series?fields=device_name",
        SOURCE + "/series?fields=status&max_points=9",
        SOURCE + "/series?fields=status&start_ms=1",
        SOURCE + "/events?code_field=other",
        SOURCE + "/events?target_code=0",
        SOURCE + "/health?start_ms=1&end_ms=4&last_seconds=1",
    ]:
        assert_error(await client.get(path, headers=auth), 400, "VALIDATION_ERROR")
    source.failure = TelemetryError("read_error", "connection refused")
    for tail in ["metadata", "series?fields=status", "events", "health"]:
        assert_error(
            await client.get(SOURCE + "/" + tail, headers=auth),
            503,
            "TELEMETRY_UNAVAILABLE",
        )


def test_metadata_cache_expiry_copy_and_source_identity():
    clock = Mock(return_value=0.0)
    cache = telemetry_service.MetadataCache(clock=clock)
    source, other = MemoryTelemetry(), MemoryTelemetry()
    source.metadata = Mock(wraps=source.metadata)
    other.metadata = Mock(wraps=other.metadata)
    args = SourceArgs(table_name="sim_normal")
    first = cache.get(source, args)
    first["fields"][0]["value_conventions"]["mutated"] = True
    clock.return_value = 599.9
    assert "mutated" not in cache.get(source, args)["fields"][0]["value_conventions"]
    assert source.metadata.call_count == 1
    cache.get(other, args)
    assert other.metadata.call_count == 1
    cache.get(source, args.model_copy(update={"table_name": "sim_f07900_blocked"}))
    assert source.metadata.call_count == 2
    clock.return_value = 600.0
    cache.get(source, args)
    assert source.metadata.call_count == 3
    with pytest.raises(TelemetryError):
        cache.get(source, args.model_copy(update={"profile_version": "bad"}))
    assert source.metadata.call_count == 3


def test_metadata_cache_does_not_cache_errors_or_serve_expired_data():
    clock = Mock(return_value=0.0)
    cache = telemetry_service.MetadataCache(clock=clock)
    source = MemoryTelemetry()
    args = SourceArgs(table_name="sim_normal")
    source.failure = TelemetryError("read_error", "fixture error")
    with pytest.raises(TelemetryError):
        cache.get(source, args)
    source.failure = None
    assert cache.get(source, args)["table_name"] == "sim_normal"
    source.failure = TelemetryError("read_error", "fixture error")
    clock.return_value = 600.0
    for _ in range(2):
        with pytest.raises(TelemetryError):
            cache.get(source, args)
    source.failure = None
    assert cache.get(source, args)["fields"]


def test_metadata_cache_coalesces_concurrent_reads():
    cache = telemetry_service.MetadataCache()
    source = MemoryTelemetry()
    source.metadata = Mock(wraps=source.metadata)
    args = SourceArgs(table_name="sim_normal")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: cache.get(source, args), range(16)))
    assert source.metadata.call_count == 1
    assert all(result == results[0] for result in results)
    assert results[0] is not results[1]


async def test_metadata_api_cache_preserves_auth_and_profile_validation(
    client, source, monkeypatch
):
    clock = Mock(return_value=0.0)
    monkeypatch.setattr(
        telemetry_service,
        "_metadata_cache",
        telemetry_service.MetadataCache(clock=clock),
    )
    auth = bearer(await account(client))
    source.metadata = Mock(wraps=source.metadata)
    for _ in range(2):
        assert (await client.get(SOURCE + "/metadata", headers=auth)).status_code == 200
    assert source.metadata.call_count == 1
    assert_error(await client.get(SOURCE + "/metadata"), 401, "UNAUTHORIZED")
    assert_error(
        await client.get(SOURCE + "/metadata?profile_version=bad", headers=auth),
        400,
        "VALIDATION_ERROR",
    )
    clock.return_value = 600.0
    source.failure = TelemetryError("read_error", "expired read failed")
    assert_error(
        await client.get(SOURCE + "/metadata", headers=auth),
        503,
        "TELEMETRY_UNAVAILABLE",
    )

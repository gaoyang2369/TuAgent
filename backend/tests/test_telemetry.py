import time
from contextlib import contextmanager

import pytest
from test_auth_and_isolation import account, assert_error, bearer
from tuagent.telemetry.contracts import TelemetryError
from tuagent.telemetry.mysql import FIELDS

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
    assert len(items) == 4 and all(
        row["description"] and row["profile_version"] == "g120_sim_v1" for row in items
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

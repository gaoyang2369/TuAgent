import json
import unittest
from typing import Any
from unittest.mock import patch

from pydantic import ValidationError

from test_telemetry import BASE, OVERVOLTAGE, MemorySource, sample
from tuagent import ToolCall, ToolExecutor, ToolRegistry, ToolResultMessage
from tuagent.telemetry import HealthSummaryArgs, register_health_summary_tool
from tuagent.telemetry.data import beijing
from tuagent.telemetry.health import _bounded_content
from tuagent.telemetry.tools import MODEL_CONTENT_BYTES


class HealthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.source = MemorySource()
        self.registry = ToolRegistry()
        register_health_summary_tool(
            self.registry, source=self.source, clock_ms=lambda: BASE + 9_000_000
        )
        self.executor = ToolExecutor(self.registry)

    async def read(self, end: int, **args: Any) -> ToolResultMessage:
        payload = {
            "table_name": OVERVOLTAGE,
            "start_ms": BASE,
            "end_ms": end,
            "signals": ["dc_voltage", "air_intake_temp"],
            **args,
        }
        return await self.executor.execute(
            ToolCall("h", "summarize_device_health", json.dumps(payload))
        )

    async def test_states_latches_and_canonical_signal_statistics(self) -> None:
        self.source.definitions["dc_voltage"].update(scale_factor=2, offset_value=1)
        self.source.data[OVERVOLTAGE] = [
            sample(-1, status="RUNNING"),
            sample(
                0, status="RUNNING", fault_code="F1", dc_voltage=5, air_intake_temp=None
            ),
            sample(
                1, status="RUNNING", fault_code="F1", dc_voltage=4, air_intake_temp=-200
            ),
            sample(2, status="?", alarm_code="A1", dc_voltage=3),
            sample(3, status="STOPPED", dc_voltage=0),
            sample(4, status="STOPPED", fault_code="F2", dc_voltage=None),
            sample(6, status="FAULT", fault_code="F2", dc_voltage=4),
            sample(7, status="FAULT", fault_code="F2", dc_voltage=None),
        ]
        receipt = await self.read(BASE + 24000)
        self.assertTrue(self.executor.is_read_only("summarize_device_health"))
        self.assertFalse(receipt.is_error, receipt.content)
        data = json.loads(receipt.content)
        self.assertEqual(data["values_are"], "canonical")
        self.assertEqual(data["coverage"]["gap_count"], 1)
        self.assertEqual(data["coverage"]["expected_points"], 8)
        states = data["status_breakdown"]
        self.assertEqual(states["invalid_status_points"], 1)
        for state in ("RUNNING", "STOPPED", "FAULT"):
            self.assertEqual(
                states[state],
                {"points": 2, "confirmed_duration_ms": 3000, "duration_ratio": 1 / 3},
            )
        fault, alarm = data["fault_summary"], data["alarm_summary"]
        self.assertEqual(
            (fault["new_trigger_count"], fault["event_count"], fault["by_code"]),
            (2, 3, {"F1": 1, "F2": 1}),
        )
        self.assertEqual(fault["latest_confirmed_trigger"]["code"], "F2")
        self.assertTrue(fault["active_at_window_end"])
        self.assertFalse(alarm["active_at_window_end"])
        self.assertEqual(alarm["by_code"], {"A1": 1})
        voltage = data["signal_stats"]["dc_voltage"]
        self.assertEqual(
            (voltage["unit"], voltage["mean"], voltage["valid_points"]), ("V", 7.4, 5)
        )
        for metric, value, i in (("max", 11, 0), ("min", 1, 3), ("latest", 9, 6)):
            ms = BASE + 3000 * i
            self.assertEqual(
                voltage[metric],
                {
                    "value": value,
                    "timestamp_ms": ms,
                    "time_beijing": beijing(ms),
                    "id": i + 1,
                    "ref": f"{OVERVOLTAGE}/g120_sim_v1/point/{ms}/{i + 1}",
                },
            )
        air = data["signal_stats"]["air_intake_temp"]
        self.assertEqual((air["mean"], air["invalid_points"]), (25, 2))
        trailing = await self.read(BASE + 30000)
        self.assertIsNone(trailing.details["fault_summary"]["active_at_window_end"])

    async def test_default_signals_and_window_limits(self) -> None:
        for name, unit in {
            "torque_actual": "N·m",
            "motor_load_rate": "%",
            "inverter_temp": "degC",
        }.items():
            self.source.definitions[name]["canonical_unit"] = unit
        self.source.data[OVERVOLTAGE] = [
            sample(
                0,
                status="RUNNING",
                torque_actual=0,
                motor_load_rate=0,
                inverter_temp=30,
            )
        ]
        result = await self.executor.execute(
            ToolCall(
                "default",
                "summarize_device_health",
                json.dumps(
                    {"table_name": OVERVOLTAGE, "start_ms": BASE, "end_ms": BASE + 3000}
                ),
            )
        )
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(
            set(result.details["signal_stats"]),
            {
                "dc_voltage",
                "speed_actual",
                "current_actual",
                "torque_actual",
                "motor_temp",
                "motor_load_rate",
                "inverter_temp",
                "air_intake_temp",
            },
        )
        for args in (
            {},
            {"last_seconds": 604801},
            {"last_seconds": 60, "signals": ["dc_voltage"] * 13},
        ):
            with self.subTest(args=args), self.assertRaises(ValidationError):
                HealthSummaryArgs.model_validate({"table_name": OVERVOLTAGE, **args})

    async def test_empty_and_conflicting_samples(self) -> None:
        empty = await self.read(BASE + 9000)
        data = empty.details
        self.assertEqual(
            (data["status"], data["coverage"]["points"]), ("no_coverage", 0)
        )
        self.assertIsNone(data["status_breakdown"]["RUNNING"]["duration_ratio"])
        self.assertIsNone(data["fault_summary"]["active_at_window_end"])
        self.assertIsNone(data["signal_stats"]["dc_voltage"]["latest"])
        self.source.data[OVERVOLTAGE] = [
            sample(0, status="RUNNING"),
            sample(1, status="RUNNING"),
            sample(1, id=99, status="STOPPED", fault_code="F1"),
        ]
        conflict = (await self.read(BASE + 6000)).details
        self.assertEqual(conflict["status_breakdown"]["total_confirmed_duration_ms"], 0)
        self.assertIsNone(conflict["fault_summary"]["active_at_window_end"])

    async def test_many_codes_counted_beyond_event_list_and_content_caps(self) -> None:
        self.source.data[OVERVOLTAGE] = [
            sample(i, status="RUNNING", fault_code=f"F{i:05d}" if i % 2 else "0")
            for i in range(2500)
        ]
        receipt = await self.read(BASE + 2500 * 3000)
        self.assertLessEqual(len(receipt.content.encode()), MODEL_CONTENT_BYTES)
        full = receipt.details["fault_summary"]
        self.assertEqual(
            (len(full["by_code"]), full["new_trigger_count"]), (1250, 1250)
        )
        self.assertEqual(
            json.loads(receipt.content)["fault_summary"]["new_trigger_count"], 1250
        )
        self.assertTrue(json.loads(receipt.content)["content_truncated"])

    async def test_one_window_scan_and_two_shared_predecessor_queries(self) -> None:
        self.source.data[OVERVOLTAGE] = [
            sample(-1, status="RUNNING", fault_code="0"),
            sample(-1, id=99, status="RUNNING", fault_code="F1"),
            sample(0, status="RUNNING", fault_code="F1", alarm_code="A1"),
            sample(1, status="RUNNING", fault_code="F1", alarm_code="A1"),
        ]
        with patch.object(self.source, "samples", wraps=self.source.samples) as samples:
            result = await self.read(BASE + 6000)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(self.source.read_count, 1)
        self.assertEqual(samples.call_count, 3)
        calls = samples.call_args_list
        self.assertEqual(calls[0].kwargs, {"limit": 1, "newest_first": True})
        self.assertEqual(calls[1].args[2:], (BASE - 3000, BASE - 2999))
        self.assertEqual(calls[2].args[2:], (BASE, BASE + 6000))
        self.assertEqual(set(calls[2].args[1]), {
            "status", "fault_code", "alarm_code", "dc_voltage", "air_intake_temp",
        })
        # Conflicting predecessor faults are unknown, but its alarms agree on zero.
        self.assertEqual(result.details["fault_summary"]["new_trigger_count"], 0)
        self.assertEqual(result.details["alarm_summary"]["new_trigger_count"], 1)
        self.assertEqual(sum(b["alarm_triggers"] for b in result.details["event_buckets"]), 1)

    async def test_trend_values_units_empty_buckets_and_trigger_boundaries(self) -> None:
        self.source.definitions["dc_voltage"].update(scale_factor=2, offset_value=1)
        self.source.data[OVERVOLTAGE] = [
            sample(i, status="RUNNING", dc_voltage=i / 3,
                   fault_code="F1" if i == 100 else "0",
                   alarm_code="A1" if i == 101 else "0")
            for i in range(200)
        ]
        result = await self.read(BASE + 3600000)
        trend = result.details["trend_buckets"]
        events = result.details["event_buckets"]
        self.assertEqual(trend["bucket_seconds"], 300)
        self.assertEqual(len(trend["labels"]), 12)
        self.assertEqual(trend["start_ms"], [BASE + i * 300000 for i in range(12)])
        voltage = trend["signals"]["dc_voltage"]
        self.assertEqual(voltage["unit"], "V")
        self.assertEqual(voltage["mean"][:2], [34, 100.67])
        self.assertEqual(voltage["max"][:2], [67, 133.67])
        self.assertEqual(voltage["min"][:2], [1, 67.67])
        self.assertEqual(voltage["mean"][2:], [None] * 10)
        self.assertEqual([b["fault_triggers"] for b in events], [0, 1] + [0] * 10)
        self.assertEqual([b["alarm_triggers"] for b in events], [0, 1] + [0] * 10)
        self.assertEqual([b["start_ms"] for b in events], trend["start_ms"])
        # Full-window evidence retains precision even though chart points are rounded.
        self.assertAlmostEqual(result.details["signal_stats"]["dc_voltage"]["mean"], 67.3333333333)

    async def test_adaptive_widths_short_long_and_empty_windows(self) -> None:
        for seconds, preferred in (
            (0.001, None), (1, None), (59, None), (3600, 300), (7200, 300),
            (7201, None), (43200, 1800), (43201, 3600), (86400, 3600),
            (129600, None), (345600, 10800), (604800, 21600),
        ):
            with self.subTest(seconds=seconds):
                end = BASE + int(seconds * 1000)
                result = await self.read(end)
                trend = result.details["trend_buckets"]
                count = len(trend["start_ms"])
                self.assertGreaterEqual(count, 12)
                self.assertLessEqual(count, 32)
                if preferred:
                    self.assertEqual(trend["bucket_seconds"], preferred)
                self.assertEqual(len(result.details["event_buckets"]), count)
                self.assertEqual(result.details["event_buckets"][-1]["end_ms"], end)
                self.assertEqual(trend["signals"]["dc_voltage"]["mean"], [None] * count)

    async def test_code_changes_gaps_and_continuations_are_not_new_triggers(self) -> None:
        self.source.data[OVERVOLTAGE] = [
            sample(-1, status="FAULT", fault_code="F1"),
            sample(0, status="FAULT", fault_code="F1"),
            sample(1, status="FAULT", fault_code="F2"),
            sample(2, status="RUNNING"),
            sample(4, status="FAULT", fault_code="F2"),
            sample(5, status="RUNNING"),
            sample(6, status="FAULT", fault_code="F3"),
            sample(7, status="FAULT", fault_code="F3"),
        ]
        result = await self.read(BASE + 24000)
        summary = result.details["fault_summary"]
        self.assertEqual(summary["event_count"], 4)
        self.assertEqual(summary["by_code"], {"F3": 1})
        self.assertEqual(summary["new_trigger_count"], 1)
        self.assertTrue(summary["active_at_window_end"])
        self.assertEqual(summary["latest_confirmed_trigger"]["trigger"]["timestamp_ms"], BASE + 18000)
        self.assertEqual(sum(b["fault_triggers"] for b in result.details["event_buckets"]), 1)

    async def test_content_discards_chart_detail_before_primary_evidence(self) -> None:
        self.source.data[OVERVOLTAGE] = [sample(0, status="RUNNING")]
        result = (await self.read(BASE + 3600000)).details
        result["trend_buckets"]["signals"]["large"] = {"mean": [1] * 16000}
        original = json.dumps(result, ensure_ascii=False)
        view = json.loads(_bounded_content(result))
        self.assertTrue(view["content_truncated"])
        self.assertNotIn("large", view["trend_buckets"]["signals"])
        for key in ("status_breakdown", "fault_summary", "alarm_summary", "signal_stats"):
            self.assertEqual(view[key], result[key])
        self.assertLessEqual(len(_bounded_content(result).encode()), MODEL_CONTENT_BYTES)
        self.assertEqual(json.dumps(result, ensure_ascii=False), original)

    async def test_row_limit_still_includes_predecessor_duplicates(self) -> None:
        self.source.data[OVERVOLTAGE] = [sample(i, status="RUNNING") for i in (-1, 0, 1)]
        with patch("tuagent.telemetry.events.MAX_WINDOW_ROWS", 2):
            result = await self.read(BASE + 6000)
        self.assertTrue(result.is_error)
        self.assertEqual(result.details["status"], "window_row_limit")

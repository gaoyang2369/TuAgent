import json
import unittest
from typing import Any

from pydantic import ValidationError

from test_telemetry import BASE, OVERVOLTAGE, MemorySource, sample
from tuagent import ToolCall, ToolExecutor, ToolRegistry, ToolResultMessage
from tuagent.telemetry import HealthSummaryArgs, register_health_summary_tool
from tuagent.telemetry.data import beijing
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

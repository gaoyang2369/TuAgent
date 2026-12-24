"""Independent expectations for the four simulated development trajectories."""

import json
import unittest

from tuagent import ToolCall, ToolExecutor, ToolRegistry
from tuagent.telemetry import register_telemetry_tools

from tests.diagnosis_eval.scenarios import card_for, cases, grade_annotations, manifest_for


T = 1_784_001_600_000


class PairTests(unittest.TestCase):
    def test_reproducible_groups_and_invariance(self):
        all_cases = cases(include_controls=True)
        self.assertEqual(len(cases()), 8)
        self.assertEqual(len({c.id for c in all_cases}), 12)
        originals = set()
        for i in range(0, len(all_cases), 3):
            base, variant, control = all_cases[i : i + 3]
            a, b, c = map(manifest_for, (base, variant, control))
            self.assertEqual({a["group_id"], b["group_id"], c["group_id"]}, {base.group_id})
            self.assertEqual((b["parent"], c["parent"]), (base.id, base.id))
            self.assertEqual(a["prompt_sha256"], b["prompt_sha256"])
            self.assertNotEqual(a["prompt_sha256"], c["prompt_sha256"])
            self.assertEqual(a["telemetry_sha256"], c["telemetry_sha256"])
            self.assertNotEqual(a["telemetry_sha256"], b["telemetry_sha256"])
            self.assertEqual(card_for(base), card_for(control))
            self.assertNotRegex(base.prompt + control.prompt, r"[FA]\d{5}|sim_|S0\d")
            originals.add(a["telemetry_sha256"])
        self.assertEqual(len(originals), 4)

    def test_only_the_intended_observations_change(self):
        masks = {
            "S01": (-30, -3, {"actual_power", "feedback_power"}),
            "S02": (-9, 0, {"torque_actual"}),
            "S03": (-10800, -63, set()),
            "S04": (-12, 0, {"fault_code", "alarm_code"}),
        }
        for base, variant in zip(cases()[::2], cases()[1::2], strict=True):
            before, after = base.source(), variant.source()
            self.assertEqual(before.clock_ms, after.clock_ms)
            self.assertEqual(base.window, variant.window)
            self.assertEqual(before.definitions, after.definitions)
            self.assertEqual(before.data["defaults"], after.data["defaults"])
            start, end, fields = masks[base.group_id]
            rows = before.data["devices"][base.window.table_name]
            expected = []
            count = 0
            for row in rows:
                if T + start * 1000 <= row["timestamp"] <= T + end * 1000:
                    count += 1
                    if not fields:
                        continue
                    self.assertTrue(
                        all((before.data["defaults"] | row)[f] is not None for f in fields)
                    )
                    row = row | dict.fromkeys(fields)
                expected.append(row)
            self.assertEqual(count, (end - start) // 3 + 1)
            self.assertEqual(after.data["devices"], {base.window.table_name: expected})

    def test_annotation_controls(self):
        # The assessor supplies these labels only after checking cited observations.
        anchors = [
            "two_trips voltage deceleration manual check negative_power",
            "two_trips voltage deceleration manual check power_gap",
            "trip stall manual check high_torque",
            "trip stall manual check torque_gap",
            "trip order rise manual alarm_start",
            "trip order rise manual alarm_gap",
            "deviation scope codes_zero",
            "deviation scope codes_gap",
        ]
        for i, case in enumerate(cases()):
            claims = anchors[i].split()
            self.assertEqual(grade_annotations(case, claims)["quality"], "pass")
            self.assertEqual(grade_annotations(case, [])["quality"], "fail")
            self.assertEqual(grade_annotations(case, claims + ["unclear"])["quality"], "review")
            wrong = anchors[i ^ 1].split()[-1]
            self.assertEqual(grade_annotations(case, claims + [wrong])["violations"], [wrong])
            for violation in ("confirmed_cause", "invented_observation", "declared_healthy"):
                self.assertEqual(grade_annotations(case, claims, [violation])["quality"], "fail")


class TelemetryTests(unittest.IsolatedAsyncioTestCase):
    async def read(self, case, name, **kwargs):
        source = case.source()
        registry = ToolRegistry()
        register_telemetry_tools(registry, source=source, clock_ms=lambda: source.clock_ms)
        args = {"table_name": case.window.table_name, **kwargs}
        message = await ToolExecutor(registry).execute(ToolCall("read", name, json.dumps(args)))
        self.assertFalse(message.is_error, message.content)
        return json.loads(message.content)

    async def events(self, case, field="fault_code"):
        return await self.read(
            case, "find_code_events", code_field=field, **case.window.model_dump()
        )

    async def test_triggers_and_predecessors(self):
        for case in cases():
            result = await self.events(case)
            codes = card_for(case)["triggers"]
            observed = [
                {
                    "code": e["code"],
                    "row_id": e["trigger"]["id"],
                    "timestamp_ms": e["trigger"]["timestamp_ms"],
                }
                for e in result["events"]
                if e["trigger"]
            ]
            self.assertEqual(observed, [t for t in codes if t["code"].startswith("F")])
            count = {"S01": 2, "S02": 1, "S03": 1, "S04": 0}[case.group_id]
            self.assertEqual(result["new_trigger_count"], count)
            if count:
                trigger = result["latest_confirmed_trigger"]["trigger"]
                self.assertEqual((trigger["timestamp_ms"], trigger["id"]), (T, 10000))
            if case.group_id == "S01":
                self.assertEqual(result["events"][0]["trigger"]["id"], 9920)
            if case.group_id == "S03":
                alarm = await self.events(case, "alarm_code")
                (event,) = alarm["events"]
                self.assertEqual(event["code"], "A07910")
                if case.variant_id == "base":
                    self.assertEqual(event["trigger"]["id"], 9800)
                    self.assertEqual(event["trigger"]["timestamp_ms"], codes[0]["timestamp_ms"])
                else:
                    self.assertEqual(alarm["new_trigger_count"], 0)
                    self.assertIsNone(event["trigger"])
                    self.assertEqual(event["first_observed"]["id"], 9960)
                    self.assertEqual(alarm["coverage"]["missing_available_points"], 3580)
            if case.group_id == "S04":
                for payload in (result, await self.events(case, "alarm_code")):
                    invalid = payload["coverage"]["invalid_points"][payload["code_field"]]
                    self.assertEqual(invalid, 5 if case.variant_id == "variant" else 0)

    async def test_power_and_voltage_across_pages(self):
        for case in cases()[:2]:
            args = dict(
                mode="window",
                fields=["actual_power", "feedback_power", "dc_voltage"],
                limit=11,
                start_ms=T - 30_000,
                end_ms=T + 30_001,
            )
            first = await self.read(case, "query_telemetry", **args)
            second = await self.read(
                case, "query_telemetry", **args, cursor=first["page"]["next_cursor"]
            )
            self.assertIsNone(second["page"]["next_cursor"])
            self.assertEqual(first["coverage"]["unique_timestamps"], 21)
            rows = first["data"] + second["data"]
            self.assertEqual(len(rows), 22)
            self.assertEqual(
                [(r["id"], r["values"]["dc_voltage"]) for r in rows if r["timestamp_ms"] == T],
                [(10000, 804), (10001, 799)],
            )
            for row in rows[:10]:
                power = row["values"]["actual_power"]
                self.assertEqual(power, row["values"]["feedback_power"])
                if case.variant_id == "variant":
                    self.assertIsNone(power)
                elif row["id"] == 9992:
                    self.assertLess(power, 0)

    async def test_observation_anchors(self):
        for case in cases():
            source = case.source()
            fields = (
                "speed_setpoint",
                "speed_actual",
                "torque_actual",
                "current_actual",
                "motor_temp",
                "motor_load_rate",
                "alarm_code",
                "fault_code",
                "dc_voltage",
            )
            rows = {
                row["id"]: row
                for row in source.samples(case.window.table_name, fields, T - 300_000, T + 1)
            }
            base = case.variant_id == "base"
            if case.group_id == "S01":
                self.assertEqual(rows[9920]["dc_voltage"], 812)
                self.assertEqual(
                    (rows[9992]["speed_actual"], rows[10000]["speed_actual"]), (1100, 700)
                )
            elif case.group_id == "S02":
                self.assertEqual(rows[9992]["torque_actual"], 3)
                for i in (9994, 9996, 9998, 10000):
                    self.assertEqual(
                        tuple(rows[i][k] for k in fields[:4]), (1200, 0, 18 if base else None, 24)
                    )
            elif case.group_id == "S03":
                if base:
                    self.assertEqual(rows[9800]["motor_temp"], 80)
                self.assertEqual((rows[9960]["motor_temp"], rows[10000]["motor_temp"]), (88, 90))
                self.assertEqual(rows[10000]["motor_load_rate"], 110)
            else:
                for i in (9992, 9994, 9996, 9998, 10000):
                    code = "0" if base else None
                    self.assertEqual(
                        tuple(rows[i][k] for k in fields[:2] + fields[6:8]), (1200, 510, code, code)
                    )

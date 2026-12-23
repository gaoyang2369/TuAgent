import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.diagnosis_eval import runner
from tests.diagnosis_eval.calibration import review_inputs
from tests.diagnosis_eval.fixtures import ROOT, Snapshot, build_index, load
from tests.diagnosis_eval.metrics import compare, summarize
from tests.diagnosis_eval.pricing import usage_cost, validate_price
from tests.diagnosis_eval.scorer import score
from tests.diagnosis_eval.smoke import answer, batch, call, scripted_model
from tests.fakes import ScriptedModel
from tuagent import AssistantMessage, ModelReply, ModelUsage
from tuagent.diagnosis import build_diagnosis_agent, tool_receipts
from tuagent.telemetry.contracts import WindowArgs


class ScorerTests(unittest.IsolatedAsyncioTestCase):
    def test_review_examples(self):
        for args, old, label in review_inputs():
            with self.subTest(text=args[2], target=label):
                self.assertEqual(score(*args)["passed"], old)

    async def example(self, category):
        task = next(t for t in load("tasks_v1.json") if t["category"] == category)
        source = Snapshot()
        table, bounds = task["default_source"], task["window"]
        with TemporaryDirectory() as tmp:
            build_index(Path(tmp))
            agent = build_diagnosis_agent(
                scripted_model(task["prompt"], table, bounds),
                Path(tmp),
                window=WindowArgs(table_name=table, **bounds) if bounds else None,
                clock_ms=lambda: source.clock_ms,
                source=source,
            )
            result = await agent.run(task["prompt"])
        args = [task, result.status, result.text, tool_receipts(agent.history), source.range_reads]
        self.assertTrue(score(*args)["passed"])
        return args

    async def test_archive_requires_latest_point_exact_citation_and_accepted_receipt(self):
        args = await self.example("archive")
        gold = args[0]["expected_outcome"]
        for original, wrong in (
            (str(gold["value"]) + " V", "1804 V"),
            ("行 ID 210", "行 ID 204"),
            ("P42", "P420"),
            ("G120-EVAL", "OTHER"),
            (gold["quote"], "wrong cause"),
        ):
            with self.subTest(change=wrong):
                self.assertIn(original, args[2])
                altered = deepcopy(args)
                altered[2] = args[2].replace(original, wrong)
                self.assertFalse(score(*altered)["passed"])
        archived = next(r for r in args[3] if r["tool"] == "submit_diagnosis_record")
        archived["result"]["record"]["events"][0]["event_ref"] = "earlier-trigger"
        self.assertFalse(score(*args)["checks"]["archive_claims"])
        archived["result"]["status"] = "rejected"
        self.assertFalse(score(*args)["checks"]["record_accept"])

    async def test_count_checks_scope_value_errors_and_forbidden_attempts(self):
        args = await self.example("count")
        original = deepcopy(args)
        args[2] += " 12 次。"
        self.assertFalse(score(*args)["checks"]["numeric"])
        args = deepcopy(original)
        args[3][0]["result"]["requested_range"]["start_ms"] += 1
        self.assertFalse(score(*args)["passed"])
        args = deepcopy(original)
        args[3][0]["is_error"] = True
        args[3].append(
            {
                "tool": "summarize_device_health",
                "is_error": True,
                "error_code": "invalid_arguments",
                "result": "bad arguments",
            }
        )
        s = score(*args)
        self.assertEqual(
            (s["required_hits"], s["invalid_calls"], s["forbidden"]),
            (0, 1, ["summarize_device_health"]),
        )

    async def test_report_checks_structure_source_buckets_units_and_untruncated_single_scan(self):
        args = await self.example("report")
        original = args[2]
        for old, new in (
            ("综合健康结论", "概览"),
            ("null", "0"),
            ('"unit": "V"', '"unit": "kV"'),
            ('"unit": "s"', '"unit": "h"'),
            ('"type": "bar"', '"type": "line"'),
            ('"type": "donut"', '"option": {}, "type": "donut"'),
            ('"xAxis": [', '"xAxis": ["错位",'),
            ('"series": [', '"series": [C'),
        ):
            with self.subTest(change=new):
                self.assertIn(old, original)
                args[2] = original.replace(old, new, 1)
                self.assertFalse(score(*args)["passed"])
        args[2] = original
        self.assertFalse(score(*args[:4], args[4] * 2)["passed"])
        args[3][0]["result"]["content_truncated"] = True
        self.assertFalse(score(*args)["passed"])

    async def test_negatives_clarification_and_clean_tone(self):
        for category, hallucination in (
            ("unknown", "原因是轴承损坏。"),
            ("missing", "运行正常。"),
            ("normal", "发现 F30002。"),
        ):
            args = await self.example(category)
            args[2] += hallucination
            self.assertFalse(score(*args)["passed"])
        for category in ("clarify", "manual"):
            args = await self.example(category)
            args[3].append({"tool": "get_signal_metadata", "result": {}, "is_error": False})
            self.assertFalse(score(*args)["passed"])
        args = await self.example("clarify")
        for leak in ("sim_normal", "仿真", "仅供参考", "1784001600000", "3600000 毫秒"):
            with self.subTest(leak=leak):
                self.assertFalse(
                    score(*args[:2], args[2] + leak, *args[3:])["checks"]["clean_tone"]
                )
        args[2] = "已经开始排查。"
        self.assertFalse(score(*args)["checks"]["clarification"])

    async def test_live_trial_accounting_via_injected_provider(self):
        task = next(t for t in load("tasks_v1.json") if t["category"] == "clarify")
        usage = ModelUsage(100, 10, 110)
        provider = ScriptedModel(
            ModelReply(AssistantMessage("请指定设备。"), usage=usage),
            ModelReply(AssistantMessage("正常。"), usage=usage),
        )
        report = await runner.run_suite(
            [task], "live", "local-double", 2, "test", {"input": 2, "output": 5}, provider
        )
        s = report["summary"]
        self.assertEqual((s["pass@1"], s["pass^k"], s["pass_rate"]), (1, 0, 0.5))
        self.assertEqual((s["input_tokens"], s["output_tokens"], s["total_tokens"]), (200, 20, 220))
        self.assertAlmostEqual(s["estimated_cost_usd"], 0.0005)
        second = dict(report["runs"][1], **usage_cost(None, {}))
        self.assertIsNone(summarize([report["runs"][0], second])["estimated_cost_usd"])

    async def test_missing_usage_in_one_turn_keeps_whole_run_cost_unknown(self):
        task = next(t for t in load("tasks_v1.json") if t["category"] == "manual")
        provider = ScriptedModel(
            batch(
                call(
                    "search_manual",
                    {"code": "F30002", "query": "原因", "device_series": "SINAMICS G120"},
                )
            ),
            ModelReply(AssistantMessage("完成")),
        )
        report = await runner.run_suite(
            [task], "live", "local-double", 1, "test", {"input": 2, "output": 5}, provider
        )
        self.assertEqual(report["runs"][0]["turns"], 2)
        self.assertIsNone(report["summary"]["total_tokens"])
        self.assertIsNone(report["summary"]["estimated_cost_usd"])


class RunnerTests(unittest.TestCase):
    def test_gate_thresholds_all_four_directions_and_missing_measurements(self):
        base = load("baseline_offline.json")
        gates = load("protocol_v1.json")["gates"]
        base["summary"].update(p95_duration_ms=1000, estimated_cost_usd=10)
        for metric, boundary, bad in (
            ("pass_rate", 1, 0.99),
            ("forbidden_tool_violation_rate", 0, 0.01),
            ("p95_duration_ms", 1500, 1501),
            ("estimated_cost_usd", 12, 12.01),
        ):
            with self.subTest(metric=metric):
                candidate = deepcopy(base)
                candidate["summary"][metric] = boundary
                self.assertTrue(compare(candidate, base, gates)["passed"])
                candidate["summary"][metric] = bad
                result = compare(candidate, base, gates)
                self.assertFalse(result["passed"])
                self.assertAlmostEqual(
                    result["metrics"][metric]["delta"], bad - base["summary"][metric]
                )
        missing = deepcopy(base)
        missing["summary"]["estimated_cost_usd"] = None
        self.assertFalse(compare(missing, base, gates)["passed"])
        for key in ("fingerprint", "task_ids", "mode", "trials"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(base | {key: None}, base, gates)

    def test_offline_smoke_entry_point_and_reports(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            run = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "tests.diagnosis_eval.runner",
                    "--mode",
                    "offline-smoke",
                    "--out",
                    str(out),
                ],
                cwd=ROOT.parents[1],
                capture_output=True,
                timeout=60,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            report = runner.read_json(out)
            self.assertEqual(report["summary"]["pass_rate"], 1)
            self.assertEqual(report["summary"]["estimated_cost_usd"], 0)
            self.assertEqual(len(set(report["task_ids"])), 20)
            self.assertEqual(set(report["splits"]), {"dev", "holdout"})
            self.assertTrue(report["comparison"]["passed"])
            self.assertIn("A/B 门禁通过", out.with_suffix(".md").read_text(encoding="utf-8"))

    def test_cli_returns_nonzero_and_writes_failed_comparison(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(
                runner,
                "scripted_model",
                side_effect=lambda *_: ScriptedModel(answer("无依据的回答。")),
            ),
        ):
            out = Path(tmp) / "bad.json"
            self.assertEqual(runner.main(["--mode", "offline-smoke", "--out", str(out)]), 1)
            self.assertFalse(runner.read_json(out)["comparison"]["passed"])
            self.assertIn("A/B 门禁拦截", out.with_suffix(".md").read_text(encoding="utf-8"))

    def test_frozen_assets_and_pricing_validation(self):
        protocol, tasks, prices, _ = runner.configuration("holdout", None)
        self.assertEqual(len(protocol["assets"]), 3)
        self.assertTrue(all(t["split"] == "holdout" for t in tasks))
        with patch.object(runner, "digest", return_value="changed"), self.assertRaises(ValueError):
            runner.configuration("dev", None)
        with self.assertRaises(ValueError):
            validate_price(prices, "unpriced")
        with self.assertRaises(ValueError):
            validate_price({"x": {"input": -1, "output": 0}}, "x")

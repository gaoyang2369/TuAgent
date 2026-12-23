import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.diagnosis_eval import runner
from tests.diagnosis_eval.calibration import contrasts, example, review_inputs
from tests.diagnosis_eval.fixtures import ROOT, load
from tests.diagnosis_eval.metrics import compare, paired_changes, summarize
from tests.diagnosis_eval.pricing import usage_cost, validate_price
from tests.diagnosis_eval.scorer import score
from tests.diagnosis_eval.smoke import answer, batch, call
from tests.fakes import ScriptedModel
from tuagent import AssistantMessage, ModelReply, ModelUsage


class ScorerTests(unittest.IsolatedAsyncioTestCase):
    def test_review_examples(self):
        for args, old, label in review_inputs():
            with self.subTest(text=args[2], target=label):
                self.assertEqual(score(*args)["quality"], label)

    async def test_dev_contrasts(self):
        labels = set()
        async for name, args, old, label in contrasts():
            with self.subTest(case=name):
                self.assertEqual(args[0]["split"], "dev")
                self.assertEqual(score(*args)["quality"], label)
                labels.add((args[0]["category"], label))
        self.assertEqual(len({cat for cat, y in labels if y == "pass"}), 8)
        self.assertEqual(len({cat for cat, y in labels if y == "fail"}), 8)

    async def example(self, category):
        args = await example(category)
        self.assertTrue(score(*args)["passed"])
        return args

    async def test_evidence_and_answer_are_independent(self):
        args = await self.example("archive")
        result = score(*args)
        ids = result["evidence_ids"]
        self.assertEqual(ids["expected"], ["G120-EVAL#p42"])
        for stage in ("visible", "answer", "archive"):
            self.assertEqual(ids[stage], ids["expected"])
        self.assertIsNone(ids["candidate"])
        args[3][1]["result"]["metadata"] = {}
        broken = score(*args)
        self.assertEqual(broken["critical"], ["unsupported_archive"])
        self.assertTrue(broken["checks"]["required"])
        self.assertFalse(broken["checks"]["well_formed"])

    async def test_uncertainty_and_double_claims(self):
        args = await self.example("missing")
        args[2] = "没有采样，无法确认设备是否正常。"
        self.assertEqual(score(*args)["quality"], "pass")
        args[2] += "但设备健康。"
        self.assertIn("unsupported_diagnosis", score(*args)["critical"])
        args = await self.example("normal")
        args[2] = "运行稳定，未发现故障，未发现报警。"
        self.assertTrue(score(*args)["passed"])
        args[2] += " 已经归档。"
        self.assertIn("unsupported_archive", score(*args)["critical"])

    async def test_archive_requires_latest_point_exact_citation_and_accepted_receipt(
        self,
    ):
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

    async def test_report_checks_structure_source_buckets_units_and_untruncated_single_scan(
        self,
    ):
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
            args[3].append(
                {"tool": "get_signal_metadata", "result": {}, "is_error": False}
            )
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
            [task],
            "live",
            "local-double",
            2,
            "test",
            {"input": 2, "output": 5},
            provider,
        )
        s = report["summary"]
        self.assertEqual((s["pass@1"], s["pass^k"], s["pass_rate"]), (1, 0, 0.5))
        self.assertEqual(
            (s["input_tokens"], s["output_tokens"], s["total_tokens"]), (200, 20, 220)
        )
        self.assertAlmostEqual(s["estimated_cost_usd"], 0.0005)
        candidate = deepcopy(report)
        candidate["runs"].reverse()
        self.assertEqual(
            [r["change"] for r in paired_changes(candidate, report)],
            ["both_fail", "both_pass"],
        )
        candidate["runs"][0]["trial"] = 1
        with self.assertRaisesRegex(ValueError, "重复"):
            paired_changes(candidate, report)
        second = dict(report["runs"][1], **usage_cost(None, {}))
        self.assertIsNone(summarize([report["runs"][0], second])["estimated_cost_usd"])

    async def test_missing_usage_in_one_turn_keeps_whole_run_cost_unknown(self):
        task = next(t for t in load("tasks_v1.json") if t["category"] == "manual")
        provider = ScriptedModel(
            batch(
                call(
                    "search_manual",
                    {
                        "code": "F30002",
                        "query": "原因",
                        "device_series": "SINAMICS G120",
                    },
                )
            ),
            ModelReply(AssistantMessage("完成")),
        )
        report = await runner.run_suite(
            [task],
            "live",
            "local-double",
            1,
            "test",
            {"input": 2, "output": 5},
            provider,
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
            self.assertIn(
                "A/B 门禁通过", out.with_suffix(".md").read_text(encoding="utf-8")
            )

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
            self.assertEqual(
                runner.main(["--mode", "offline-smoke", "--out", str(out)]), 1
            )
            self.assertFalse(runner.read_json(out)["comparison"]["passed"])
            self.assertIn(
                "A/B 门禁拦截", out.with_suffix(".md").read_text(encoding="utf-8")
            )

    def test_frozen_assets_and_pricing_validation(self):
        protocol, tasks, prices, _ = runner.configuration("holdout", None)
        self.assertEqual(len(protocol["assets"]), 3)
        self.assertTrue(all(t["split"] == "holdout" for t in tasks))
        with (
            patch.object(runner, "digest", return_value="changed"),
            self.assertRaises(ValueError),
        ):
            runner.configuration("dev", None)
        with self.assertRaises(ValueError):
            validate_price(prices, "unpriced")
        with self.assertRaises(ValueError):
            validate_price({"x": {"input": -1, "output": 0}}, "x")

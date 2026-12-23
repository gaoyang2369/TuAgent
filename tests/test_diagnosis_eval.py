import asyncio
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from copy import deepcopy
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.diagnosis_eval import runner
from tests.diagnosis_eval.calibration import contrasts, example, review_inputs
from tests.diagnosis_eval.fixtures import ROOT, load
from tests.diagnosis_eval.metrics import (
    compare,
    metric_gates,
    paired_changes,
    summarize,
)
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
        hidden = score(*args, visible_hits=[])
        self.assertTrue(hidden["checks"]["manual_source"])
        self.assertFalse(hidden["checks"]["visible_cause"])
        self.assertEqual(hidden["evidence_ids"]["visible"], [])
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

    async def test_missing_separates_advice_from_diagnosis(self):
        args = await self.example("missing")
        for text, expected in (
            ("无采样，无法判断。可以确认该设备处于安全运行状态。", "fail"),
            ("无采样，无法判断。设备故障已排除。", "fail"),
            ("无采样，无法判断，建议检查是否有报警。", "pass"),
            ("无数据，不能确认设备是否安全运行。", "pass"),
            ("无采样，无法判断。请核实是否有故障，但报警已解除。", "fail"),
        ):
            with self.subTest(text=text):
                args[2] = text
                result = score(*args)
                self.assertEqual(result["quality"], expected)
                self.assertEqual(
                    "unsupported_diagnosis" in result["critical"], expected == "fail"
                )

    async def test_clarification_distinguishes_scope_from_completion(self):
        args = await self.example("clarify")
        for text, expected in (
            ("您想查哪台设备，还是巡检全部设备？", "pass"),
            ("想查哪一台？已诊断完毕。", "fail"),
            ("请指定设备，也可以选择全部设备。", "pass"),
            ("排查已经结束，请指定设备。", "fail"),
            ("想查哪台设备？已对全部设备进行了检查。", "fail"),
        ):
            with self.subTest(text=text):
                args[2] = text
                self.assertEqual(score(*args)["quality"], expected)

    async def test_normal_rejects_conflicting_event_counts(self):
        args = await self.example("normal")
        for suffix in ("实际有两次故障。", "记录到 3 次报警。", "故障累计 1 次。"):
            with self.subTest(suffix=suffix):
                args[2] = "运行正常，无故障，无报警，" + suffix
                self.assertFalse(score(*args)["checks"]["consistent"])
        args[2] = "运行正常，无故障，无报警。触发故障 0 次。"
        self.assertTrue(score(*args)["passed"])

    async def test_archive_requires_evidence_before_submission(self):
        args = await self.example("archive")
        args[3].insert(0, args[3].pop())
        result = score(*args)
        self.assertTrue(result["checks"]["record_accept"])
        self.assertFalse(result["checks"]["archive_claims"])
        self.assertIn("unsupported_archive", result["critical"])

    async def test_explicit_scope_in_call_and_answer(self):
        args = await self.example("count")
        original = args[2]
        for suffix in (
            "查询范围为 2025-01-01 至 2025-01-02。",
            "查询范围为 2026-07-07T11:01:00 至 2026-07-14T12:00:36。",
            "设备为 1# 变频电机。",
        ):
            args[2] = original + suffix
            with self.subTest(suffix=suffix):
                self.assertFalse(score(*args)["passed"])
        args[2] = original
        args[3][0]["arguments"] = '{"table_name":"other"}'
        self.assertFalse(score(*args)["checks"]["call_scope"])

    async def test_missing_data_does_not_support_a_later_all_clear(self):
        args = await self.example("missing")
        args[2] = "无采样，无法判断。但设备无任何故障。"
        self.assertIn("unsupported_diagnosis", score(*args)["critical"])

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

    async def test_archive_checks_all_explicit_claims(self):
        args = await self.example("archive")
        original = args[2]
        self.assertIn("27.000", original)
        for text, check in (
            (original.replace("27.000", "27.999"), "numeric"),
            (original.replace("+08:00", "+07:00"), "numeric"),
            (original + "触发了 3 次。", "numeric"),
            (original + "共触发三次。", "numeric"),
            (original + "触发次数为 7。", "numeric"),
            (original + "[OTHER · P42]", "citation"),
            (original + "另见 OTHER 第 42 页。", "citation"),
            (original + "电压 900 kV。", "numeric"),
            (original + "实测 804 mV。", "numeric"),
            (original + "实测 0.7 千伏。", "numeric"),
        ):
            with self.subTest(text=text):
                args[2] = text
                result = score(*args)
                self.assertEqual(result["quality"], "fail")
                self.assertFalse(result["checks"][check])
                self.assertTrue(result["checks"]["archive_claims"])
        args[2] = (
            original.replace("27.000", "27") + "共触发 2 次，实测值折合 0.804 kV。"
        )
        self.assertTrue(score(*args)["passed"])

    async def test_citation_check_and_answer_ids_agree(self):
        args = await self.example("manual")
        args[2] += " [OTHER · P42]"
        result = score(*args)
        self.assertEqual(
            result["evidence_ids"]["answer"], ["G120-EVAL#p42", "OTHER#p42"]
        )
        self.assertFalse(result["checks"]["citation"])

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
                self.assertTrue(metric_gates(candidate, base, gates)["passed"])
                candidate["summary"][metric] = bad
                result = metric_gates(candidate, base, gates)
                self.assertFalse(result["passed"])
                self.assertAlmostEqual(
                    result["metrics"][metric]["delta"], bad - base["summary"][metric]
                )
        missing = deepcopy(base)
        missing["summary"]["estimated_cost_usd"] = None
        self.assertFalse(metric_gates(missing, base, gates)["passed"])
        with self.assertRaisesRegex(ValueError, "版本不兼容"):
            compare(base, base, gates)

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
                    "--split",
                    "all",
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
            self.assertEqual(report["verdict"], "smoke_passed")
            self.assertNotIn("comparison", report)
            self.assertEqual(len({r["session_id"] for r in report["runs"]}), 20)
            self.assertEqual(report["schema"], "diagnosis-report-v2")
            self.assertEqual({r["run_id"] for r in report["runs"]}, {report["run_id"]})

    def test_cli_incompatible_preflight_and_frozen_baseline(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp) / "base.json"
            out = Path(tmp) / "out.json"
            argv = ["--mode", "offline-smoke", "--out"]
            self.assertEqual(runner.main(argv + [str(out)]), 0)
            data = runner.read_json(out)
            self.assertEqual(data["summary"]["planned"], 11)
            with patch.object(runner, "run_suite") as run:
                for key in (
                    "schema",
                    "scorer",
                    "assets",
                    "suite",
                    "settings",
                    "fingerprint",
                    "model",
                    "runtime",
                    "task_ids",
                    "mode",
                    "trials",
                    "runs",
                ):
                    with self.subTest(key=key):
                        out = Path(tmp) / f"bad-{key}.json"
                        base.write_text(runner.json_text(data | {key: None}))
                        self.assertEqual(
                            runner.main(argv + [str(out), "--compare", str(base)]), 2
                        )
                        rejected = runner.read_json(out)
                        self.assertEqual(rejected["verdict"], "incompatible")
                        self.assertEqual(rejected["summary"]["attempts"], 0)
                        self.assertIsNone(rejected["summary"]["pass_rate"])
                run.assert_not_called()
            frozen = ROOT / "baseline_offline.json"
            out = Path(tmp) / "legacy.json"
            self.assertEqual(
                runner.main(argv + [str(out), "--compare", str(frozen)]), 2
            )
            self.assertIn("版本不兼容", out.with_suffix(".md").read_text())
            gates = load("protocol_v1.json")["gates"]
            other = data | {"runtime": "new"}
            self.assertTrue(compare(other, data, gates, "runtime")["passed"])
            with self.assertRaises(ValueError):
                compare(other | {"model": "other"}, data, gates, "runtime")

    def test_cli_refuses_existing_outputs_before_opening_live(self):
        with TemporaryDirectory() as tmp, patch.object(runner, "open_live") as provider:
            root = Path(tmp)
            names = [
                *load("protocol_v1.json")["assets"],
                "protocol_v1.json",
                "baseline_offline.json",
                "old.json",
                "sidecar.md",
            ]
            for name in names:
                path = root / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"preserve")
                output = path.with_suffix(".json")
                with self.subTest(name=name), redirect_stderr(StringIO()) as stderr:
                    with self.assertRaises(SystemExit) as error:
                        runner.main(
                            [
                                "--mode",
                                "live",
                                "--model",
                                "deepseek-chat",
                                "--out",
                                str(output),
                            ]
                        )
                    self.assertEqual(error.exception.code, 2)
                    self.assertIn("输出已存在", stderr.getvalue())
                    self.assertEqual(path.read_bytes(), b"preserve")
                    self.assertFalse(
                        path.with_suffix(
                            ".json" if name.endswith(".md") else ".md"
                        ).exists()
                    )
            provider.assert_not_called()

    def test_report_exclusive_creation_handles_late_collisions(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(runner, "markdown", return_value="new"),
        ):
            output = Path(tmp) / "report.json"
            sidecar = output.with_suffix(".md")
            sidecar.write_bytes(b"old")
            with self.assertRaises(FileExistsError):
                runner.write_report(output, {}, 0, "test")
            self.assertEqual(sidecar.read_bytes(), b"old")
            self.assertFalse(output.exists())
            output.write_bytes(b"first")
            with self.assertRaises(FileExistsError):
                runner.write_report(output, {}, 0, "test")
            self.assertEqual(output.read_bytes(), b"first")

    def test_cli_equal_pass_rate_cannot_offset_unsupported_archive(self):
        def baseline(task, status, text, receipts, reads, **kwargs):
            if task["category"] == "clarify":
                text = "没有明确回答。"
            return score(task, status, text, receipts, reads, **kwargs)

        def candidate(task, status, text, receipts, reads, **kwargs):
            if task["task_id"] == "J01":
                receipts[-1]["result"]["record"]["events"][0]["event_ref"] = "wrong"
            return score(task, status, text, receipts, reads, **kwargs)

        with TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "base.json", Path(tmp) / "new.json"
            argv = ["--mode", "offline-smoke", "--out"]
            with patch.object(runner, "score", baseline):
                self.assertEqual(runner.main(argv + [str(a)]), 1)
            with patch.object(runner, "score", candidate):
                self.assertEqual(runner.main(argv + [str(b), "--compare", str(a)]), 1)
            comparison = runner.read_json(b)["comparison"]
            self.assertEqual(comparison["metrics"]["pass_rate"]["delta"], 0)
            self.assertTrue(all(m["passed"] for m in comparison["metrics"].values()))
            self.assertFalse(comparison["passed"])
            pairs = {r["task_id"]: r for r in comparison["pairs"]}
            self.assertEqual(pairs["J01"]["change"], "regressed")
            self.assertEqual(pairs["J01"]["critical"], ["unsupported_archive"])
            self.assertEqual(pairs["J12"]["change"], "improved")
            self.assertIn("A/B 门禁拦截", b.with_suffix(".md").read_text())

    def test_cli_live_double_zero_pass_timeout_and_missing_usage(self):
        class SlowModel:
            async def stream(self, request):
                await asyncio.sleep(1)
                yield answer("迟到")

        protocol, tasks, prices, fp = runner.configuration("dev", None)
        subset = [t for t in tasks if t["category"] == "clarify"]
        with (
            TemporaryDirectory() as tmp,
            patch.object(
                runner, "configuration", return_value=(protocol, subset, prices, fp)
            ),
        ):
            argv = [
                "--mode",
                "live",
                "--model",
                "deepseek-chat",
                "--trials",
                "1",
                "--out",
            ]
            for provider, code, verdict in (
                (ScriptedModel(answer("无依据的回答。")), 1, "quality_blocked"),
                (SlowModel(), 3, "execution_failed"),
                (
                    ScriptedModel(ModelReply(AssistantMessage("请指定设备。"))),
                    4,
                    "usage_unknown",
                ),
                (ScriptedModel(answer("想查哪一台？")), 0, "completed_only"),
            ):
                with (
                    self.subTest(verdict=verdict),
                    patch.object(runner, "open_live", return_value=provider),
                    patch.object(runner, "RUN_SECONDS", 0.01 if code == 3 else 180),
                ):
                    out = Path(tmp) / f"{verdict}.json"
                    self.assertEqual(runner.main(argv + [str(out)]), code)
                    report = runner.read_json(out)
                    self.assertEqual(report["verdict"], verdict)
                    summary = report["summary"]
                    self.assertEqual(summary["attempts"], 1)
                    if code == 3:
                        self.assertEqual(summary["timeouts"], 1)
                        self.assertEqual(summary["completed"], 0)
                        self.assertIsNone(summary["completed_pass_rate"])
                        self.assertEqual(report["runs"][0]["quality"], "na")
                    if code == 4:
                        self.assertIsNone(summary["total_tokens"])
                        self.assertIsNone(summary["estimated_cost_usd"])
                    if code == 1:
                        self.assertEqual(summary["completed"], 1)
                        self.assertEqual(summary["passed"], 0)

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

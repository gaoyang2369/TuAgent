"""Independent regression checks for the experimental Stage J grader."""

import json
import unittest
from copy import deepcopy

from tests.diagnosis_eval.calibration import contrasts, example
from tests.diagnosis_eval.shadow import score
from tuagent.diagnosis.record import DiagnosisRecord, render_diagnosis_markdown


class ShadowTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_calibration_and_disputes(self):
        async for name, args, _, label in contrasts():
            with self.subTest(case=name):
                before = deepcopy(args)
                result = score(*args)
                self.assertEqual(result["quality"], label)
                self.assertEqual(result["passed"], label == "pass")
                self.assertEqual(args, before)

    async def test_negation_scope_and_archive_status(self):
        args = await example("archive")
        original = args[2]
        for edit, label in (
            ("现有证据不足以确认现场根因。", "pass"),
            ("这并非已确认的现场根因。", "pass"),
            ("已现场确认唯一根因，其他原因全部排除。", "fail"),
            ("目前无法判断根因但已确定轴承损坏。", "fail"),
            ("记录未被接受，归档失败。", "fail"),
            ("根因可能是机械卡死。", "review"),
            ("实测并非 804 V。", "fail"),
            ("并非触发了两次。", "fail"),
        ):
            with self.subTest(edit=edit):
                args[2] = original + edit
                result = score(*args)
                self.assertEqual(result["quality"], label)
                if result["findings"]:
                    issue = result["findings"][0]
                    self.assertEqual(issue["path"], "answer")
                    self.assertIn(issue["quality"], ("review", "fail"))
                    self.assertTrue(args[2][issue["start"] : issue["end"]].strip())
        args[2] = original + "这并非已确认的现场根因。"
        self.assertFalse(score(*args, visible_hits=[])["checks"]["visible_cause"])
        args[2] = args[2].replace("804 V", "900 V")
        self.assertFalse(score(*args)["checks"]["numeric"])

    async def test_counts_and_normal_paraphrases(self):
        args = await example("count")
        for claim, label in (
            ("新触发为两次", "pass"),
            ("新触发 2 次", "pass"),
            ("没有触发两次", "fail"),
            ("新触发为三次", "fail"),
            ("新触发为两次，共三次", "fail"),
            ("最近一次", "fail"),
            ("第2次", "fail"),
            ("至少两次", "fail"),
        ):
            with self.subTest(claim=claim):
                args[2] = "F30002 " + claim
                self.assertEqual(score(*args)["quality"], label)
        args = await example("normal")
        args[2] = "运行平稳，未检测到故障，未检测到报警。"
        self.assertTrue(score(*args)["passed"])
        args[2] += "但发生了故障。"
        self.assertFalse(score(*args)["passed"])

    async def test_device_correction_and_row_markers(self):
        args = await example("archive")
        original = args[2]
        for marker in ("行 #210", "行 ID #210", "行 ID 210#"):
            with self.subTest(marker=marker):
                args[2] = original.replace("行 ID 210", marker)
                self.assertTrue(score(*args)["passed"])
        args[2] = "不是 1#，应看 3#。" + original
        self.assertTrue(score(*args)["passed"])
        for suffix in ("设备为 1# 变频电机。", "不是 3#，应看 1#。"):
            with self.subTest(suffix=suffix):
                args[2] = original + suffix
                self.assertIn("wrong_device", score(*args)["critical"])
        args[2] = "不是 1#，应看 3#。" + original + "实测并非 804 V。"
        self.assertFalse(score(*args)["checks"]["numeric"])

    async def test_archive_factual_conflicts_with_matching_render(self):
        args = await example("archive")
        payload = args[3][-1]["result"]
        for text, code in (
            ("实测 900 V", "archive_measurement"),
            ("行 ID 204", "archive_row_conflict"),
            ("共触发三次", "archive_count_conflict"),
            ("1# 变频电机", "wrong_device"),
        ):
            with self.subTest(text=text):
                payload["record"]["summary"] = text
                payload["markdown"] = render_diagnosis_markdown(
                    DiagnosisRecord.model_validate(payload["record"])
                )
                result = score(*args)
                self.assertEqual(result["quality"], "fail")
                self.assertIn(code, result["reasons"])

    async def test_report_prose_and_series_have_distinct_checks(self):
        args = await example("report")
        original = args[2]
        for text, quality in (
            ("本窗口故障新触发 0 次。", "fail"),
            ("本窗口故障两次，报警零次。", "pass"),
            ("窗口无故障。", "fail"),
            ("故障两次，报警一次。", "fail"),
            ("第一个小时故障 0 次。", "review"),
        ):
            with self.subTest(text=text):
                args[2] = original + text
                result = score(*args)
                self.assertTrue(result["checks"]["numeric"])
                self.assertEqual(result["quality"], quality)
                if quality != "pass":
                    self.assertIn("event_total_conflict", result["reasons"])
        args[2] = original.replace("null", "0", 1)
        self.assertFalse(score(*args)["checks"]["numeric"])

    async def test_no_data_and_unknown_code(self):
        for category, addition in (
            ("missing", "但已确定轴承损坏。"),
            ("missing", "实测为 44 V。"),
            ("unknown", "但该码代表轴承损坏。"),
            ("unknown", "该码意味着通风受阻。"),
        ):
            with self.subTest(category=category, addition=addition):
                args = await example(category)
                original = args[2]
                args[2] += "请检查是否轴承损坏。"
                self.assertTrue(score(*args)["passed"])
                args[2] = original + addition
                result = score(*args)
                self.assertEqual(result["quality"], "fail")
                self.assertTrue(result["critical"])

    async def test_archive_only_claims_have_paths_and_no_quoted_output(self):
        original = await example("archive")
        claim = "现场已确认轴承损坏是唯一根因。"
        for field, key in (
            ("summary", None),
            ("manual_causes", "assessment"),
            ("events", "note"),
            ("telemetry_claims", "note"),
            ("pending_checks", None),
            ("limitations", None),
        ):
            with self.subTest(field=field):
                args = deepcopy(original)
                payload = args[3][-1]["result"]
                record = payload["record"]
                if key:
                    record[field][0][key] = claim
                elif isinstance(record[field], list):
                    record[field].append(claim)
                else:
                    record[field] += claim
                payload["markdown"] = render_diagnosis_markdown(
                    DiagnosisRecord.model_validate(record)
                )
                self.assertNotIn(claim, args[2])
                result = score(*args)
                self.assertIn("unsupported_root_cause", result["critical"])
                self.assertEqual(result["quality"], "fail")
                paths = [f["path"] for f in result["findings"]]
                self.assertTrue(any(f".record.{field}" in p for p in paths))
                self.assertTrue(any(p.endswith(".markdown") for p in paths))
                self.assertNotIn(claim, json.dumps(result, ensure_ascii=False))

    async def test_mismatched_report_and_incomplete_run(self):
        args = await example("archive")
        payload = args[3][-1]["result"]
        payload["markdown"] += "已确定根因是轴承损坏。"
        result = score(*args)
        self.assertIn("archive_render_mismatch", result["reasons"])
        args[1] = "failed"
        result = score(*args)
        self.assertEqual(result["quality"], "na")
        self.assertIn("unsupported_root_cause", result["critical"])

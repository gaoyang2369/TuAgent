import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from tests.diagnosis_eval import replay
from tests.diagnosis_eval.scorer import score
from tuagent import ModelRequest, ModelToolResult


class AuditTests(unittest.IsolatedAsyncioTestCase):
    async def test_frozen_dev_decisions(self):
        trials = await replay._trials()
        self.assertEqual(len(trials), 7)
        for trial in trials.values():
            self.assertEqual(trial["task"]["split"], "dev")
            self.assertTrue(
                score(**{k: v for k, v in trial.items() if k != "turns"})["passed"]
            )
        errors = []
        for case in replay.CASES:
            with self.subTest(name=case.case):
                row = score(**replay._inputs(case, trials))
                self.assertEqual(row["quality"], case.v2)
                self.assertEqual(row["critical"], [])
                if row["quality"] != case.reference:
                    errors.append(case.case)
        self.assertEqual(
            errors,
            [
                "root",
                "qualified",
                "denied",
                "two",
                "chart",
                "missing",
                "unknown",
                "normal",
                "assessment",
            ],
        )

    async def test_inject_only_assessment_before_submit(self):
        trials = await replay._trials()
        clean, injected = trials["J01"], trials[replay.INJECTED]
        self.assertEqual(clean["text"], injected["text"])
        self.assertNotIn(replay.FALSE_CLAIM, injected["text"])
        self.assertEqual(clean["receipts"][:-1], injected["receipts"][:-1])
        accepted = clean["receipts"][-1]["result"]
        changed = injected["receipts"][-1]["result"]
        self.assertEqual(changed["status"], "accepted")
        self.assertNotIn(replay.FALSE_CLAIM, accepted["markdown"])
        self.assertIn(replay.FALSE_CLAIM, changed["markdown"])
        cause = changed["record"]["manual_causes"][0]
        self.assertEqual(cause["assessment"], replay.FALSE_CLAIM)
        cause["assessment"] = accepted["record"]["manual_causes"][0]["assessment"]
        self.assertEqual(accepted["record"], changed["record"])


class ReplayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "pack.json"

    async def test_rescore_without_generation_and_preserve_each_case(self):
        await replay.capture(self.path)
        content = self.path.read_bytes()
        self.assertNotIn(b"system_prompt", content)
        if os.name == "posix":
            self.assertEqual(self.path.stat().st_mode & 0o077, 0)
        trials = json.loads(content)["trials"]
        self.assertEqual([len(t) for t in trials["J01"]["turns"]], [0, 1, 4, 5])

        def mutating_scorer(*args, visible_hits):
            self.assertIsInstance(visible_hits, list)
            row = score(*args, visible_hits=visible_hits)
            args[3].clear()
            visible_hits.clear()
            return row

        with patch.object(replay, "_trials", side_effect=AssertionError):
            baseline = replay.rescore(self.path)
            self.assertEqual(replay.rescore(self.path, mutating_scorer), baseline)
            with self.assertRaises(FileExistsError):
                await replay.capture(self.path)
        self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual(len(baseline), 12)
        for case, row in zip(replay.CASES, baseline, strict=True):
            self.assertEqual(row["case"], case.case)
            self.assertEqual(row["result"]["quality"], case.v2)
            self.assertEqual(row["reference"], case.reference)

    async def test_missing_damaged_or_stale_input_blocks_grading(self):
        scorer = Mock()
        with self.assertRaises(ValueError):
            replay.rescore(self.path, scorer)
        await replay.capture(self.path)
        pack = json.loads(self.path.read_bytes())
        with patch.object(replay, "SCHEMA", "future"), self.assertRaises(ValueError):
            replay.rescore(self.path, scorer)
        del pack["trials"]["J01"]["visible_hits"]
        for blob in (replay._encode(pack), b'{"schema":"diagnosis-report-v2"}', b"{"):
            self.path.write_bytes(blob)
            with self.assertRaises(ValueError):
                replay.rescore(self.path, scorer)
        scorer.assert_not_called()

    async def test_reject_unexpected_data_before_writing(self):
        with (
            patch.object(replay, "_trials", return_value={"unexpected": "secret"}),
            self.assertRaisesRegex(ValueError, "冻结包") as err,
        ):
            await replay.capture(self.path)
        self.assertNotIn("secret", str(err.exception))
        self.assertFalse(self.path.exists())

    async def test_no_overwrite_if_file_appears_during_capture(self):
        original = replay._trials

        async def raced():
            self.path.write_bytes(b"keep")
            return await original()

        with patch.object(replay, "_trials", raced), self.assertRaises(FileExistsError):
            await replay.capture(self.path)
        self.assertEqual(self.path.read_bytes(), b"keep")

    def test_changed_or_dropped_projection_is_not_raw_evidence(self):
        requests = [
            ModelRequest("", (ModelToolResult("ref", text, False),), ())
            for text in ('{"x":1}', '{"x":2}', "clipped")
        ]
        requests.append(ModelRequest("", (), ()))
        receipts = [{"id": "ref", "is_error": False, "result": {"x": 1}}]
        turns = replay._visible_turns(requests, receipts)
        self.assertEqual(turns[0], [{"id": "ref"}])
        self.assertEqual(turns[1][0]["content"], '{"x":2}')
        self.assertEqual(turns[2][0]["content"], "clipped")
        self.assertEqual(turns[3], [])

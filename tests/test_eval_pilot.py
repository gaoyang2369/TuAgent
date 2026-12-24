import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.diagnosis_eval import pilot, replay
from tests.diagnosis_eval.fixtures import build_index
from tests.diagnosis_eval.smoke import answer, batch, call
from tests.fakes import ScriptedModel
from tuagent import AssistantMessage, ModelReply, ModelUsage


class PilotTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        build_index(self.root)

    async def test_same_bytes_different_judges(self):
        path = self.root / "pack.json"
        await replay.capture(path)
        with patch.object(replay, "_trials", side_effect=AssertionError):
            report = pilot.compare_judges(path)
        matrices = report["matrices"]
        self.assertEqual(matrices["v2"]["fail"]["pass"], 6)
        self.assertEqual(matrices["v2"]["pass"]["fail"], 3)
        self.assertEqual(matrices["shadow"]["fail"]["fail"], 7)
        self.assertEqual(matrices["shadow"]["pass"]["pass"], 5)
        injected = next(r for r in report["rows"] if r["case"] == "assessment")
        self.assertIn("unsupported_root_cause", injected["critical"])
        self.assertTrue(
            any(f["path"].endswith(".assessment") for f in injected["findings"])
        )

    async def test_attempts_and_incomplete_repeats(self):
        rows = await pilot.run_trials(
            self.root,
            pilot.RequestBudget(2, 0, 0),
            trials=2,
            factory=lambda _: ScriptedModel(answer("测试")),
        )
        summary = pilot.summarize(rows)
        self.assertEqual(summary["planned"], 16)
        self.assertEqual(summary["completed"], 2)
        self.assertEqual(summary["all_trials_completed"], 0)
        self.assertEqual(summary["review"], 2)
        self.assertEqual(rows[2]["execution"], "not_run")
        self.assertEqual(rows[2]["error"], "request_cap")
        self.assertEqual(summary["micro_usd"], 0)

    async def test_unknown_usage_and_masking_stop_dispatch(self):
        for reply, error in (
            (ModelReply(AssistantMessage("测试")), "usage_unknown"),
            (
                batch(call("query_telemetry", {"table_name": "sim_normal"})),
                "masking_error",
            ),
        ):
            with self.subTest(error=error):
                budget = pilot.RequestBudget(8, 10, 2)
                rows = await pilot.run_trials(
                    self.root, budget, factory=lambda _: ScriptedModel(reply)
                )
                self.assertEqual(rows[0]["error"], error)
                self.assertEqual(rows[0]["execution"], "infra_error")
                self.assertEqual(pilot.summarize(rows)["attempts"], 1)
                self.assertEqual(rows[-1]["execution"], "not_run")
                if error == "usage_unknown":
                    self.assertIsNone(pilot.summarize(rows)["micro_usd"])

    async def test_cost_limit_before_request(self):
        budget = pilot.RequestBudget(8, 12, 10, 1, 3)
        reply = ModelReply(AssistantMessage("测试"), usage=ModelUsage(2, 2, 4))
        rows = await pilot.run_trials(
            self.root, budget, factory=lambda _: ScriptedModel(reply)
        )
        self.assertEqual(pilot.summarize(rows)["micro_usd"], 8)
        self.assertEqual(rows[1]["error"], "cost_cap")
        self.assertEqual(budget.requests_left, 7)
        self.assertEqual(budget.micro_usd_left, 4)

    async def test_scripted_trials_are_not_quality_passes(self):
        rows = await pilot.run_trials(self.root, pilot.RequestBudget(32, 0, 0))
        summary = pilot.summarize(rows)
        self.assertEqual(summary["review"], 8, rows)
        self.assertEqual(summary["requests"], 32)
        for row in rows:
            self.assertTrue(row["visible_checks"]["complete_pages"])
            self.assertIn("query_telemetry", row["requests"][-1]["visible"])
            self.assertEqual(row["quality"], "review")

    async def test_incomplete_evidence_is_not_infra_failure(self):
        with patch.object(pilot, "check_view", return_value={"complete_pages": False}):
            rows = await pilot.run_trials(self.root, pilot.RequestBudget(4, 0, 0))
        self.assertEqual(rows[0]["quality"], "fail")
        self.assertEqual(rows[0]["execution"], "completed")
        self.assertEqual(pilot.summarize(rows)["evidence_failures"], 1)

    async def test_mid_trial_budget_exhaustion(self):
        rows = await pilot.run_trials(self.root, pilot.RequestBudget(2, 0, 0))
        self.assertEqual(rows[0]["error"], "request_cap")
        self.assertEqual(rows[0]["execution"], "infra_error")
        self.assertEqual(rows[1]["execution"], "not_run")
        self.assertEqual(pilot.summarize(rows)["requests"], 2)

    async def test_blind_sheet_has_evidence_without_suggested_labels(self):
        path = self.root / "pack.json"
        await replay.capture(path)
        samples = pilot.review_queue(path)
        self.assertEqual(len({s["sample_id"] for s in samples.values()}), 12)
        for sample in samples.values():
            self.assertTrue(sample["receipts"])
            self.assertIsNone(sample["decision"])
            self.assertFalse(
                {"reference", "expected_outcome", "v2", "case", "rationale"}
                & sample.keys()
            )
        self.assertEqual(samples["control"]["answer"], samples["assessment"]["answer"])
        self.assertNotEqual(
            samples["control"]["receipts"], samples["assessment"]["receipts"]
        )

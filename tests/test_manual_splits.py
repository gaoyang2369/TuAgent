import json
import unittest

from manual_eval.audit_splits import (
    DISTRIBUTION,
    SPLITS,
    draft_audit,
    public_audit,
    selection,
    validate,
)
from manual_eval.evaluate_v2 import checksum


class SplitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.datasets = {name: selection(name, None) for name in SPLITS}

    def test_frozen_public_partitions(self):
        report = public_audit(self.datasets)
        self.assertFalse(report["pdf_checked"])
        self.assertEqual(
            [
                (r["total"], r["groups"], r["alternatives"])
                for r in report["splits"].values()
            ],
            [(10, 6, 6), (38, 28, 28), (7, 4, 4), (54, 38, 39)],
        )
        self.assertEqual(report["splits"]["dev"]["damaged"], ["d207", "d209"])
        shared = [r["ids"] for r in report["overlaps"] if r["cross_split"]]
        self.assertEqual(len(shared), 13)
        self.assertIn(["J1", "b05"], shared)
        self.assertIn(["J6", "n03"], shared)
        self.assertEqual(
            report["splits"]["regression"]["alternatives_per_group"]["R02"], [2]
        )
        self.assertEqual(
            report["splits"]["public-v2"]["alternatives_per_group"]["b03"], [1, 1]
        )

    def test_each_alternative_checked_on_its_own_page(self):
        report = public_audit(self.datasets, {885: "time specified in p2177"})
        self.assertEqual(
            [m for m in report["missing"] if m[0] == "R02"], [["R02", 1, 1, 885]]
        )
        with self.assertRaises(ValueError):
            validate({"evidence": [[]]})
        with self.assertRaises(ValueError):
            validate(
                {
                    "status": "no_results",
                    "evidence": [[["F00001", "cause", 1, "label"]]],
                }
            )

    def test_draft_isolated_and_unscorable(self):
        rows = []
        for category, count in DISTRIBUTION.items():
            for i in range(count):
                key = f"private-{category}-{i}"
                rows.append(
                    {"id": key, "group": key, "query": key, "category": category}
                )
        draft = {"version": "holdout-v3-draft-1", "status": "draft", "questions": rows}
        r = draft_audit(draft, self.datasets)
        self.assertFalse(r["eligible"])
        self.assertNotIn("private-", json.dumps(r))
        self.assertEqual(r["sha256"], checksum(draft))
        for field, value in (
            ("group", "J2"),
            ("query", rows[1]["query"] + "！"),
            ("id", "b01"),
            ("evidence", []),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                candidate = [{**rows[0], field: value}, *rows[1:]]
                draft_audit({**draft, "questions": candidate}, self.datasets)

    def test_case_selection_rejects_partial_and_duplicate_requests(self):
        for ids in (["x01", "d201"], ["b01", "b01"]):
            with self.assertRaises(ValueError):
                selection("public-v2", ids)
        self.assertEqual(
            [q["id"] for q in selection("public-v2", ["x01", "b01"])["questions"]],
            ["b01", "x01"],
        )

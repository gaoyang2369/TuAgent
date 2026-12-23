import unittest

from manual_eval.recount import recount, visible_rank


class ArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = recount()

    def test_public_denominators(self):
        for arm, hit, support, false in (
            ("default", 1, 0, 3),
            ("rules_items", 4, 3, 0),
            ("frozen_rrf", 3, 0, 1),
            ("fusion", 16, 9, 0),
            ("rerank", 16, 9, 0),
        ):
            with self.subTest(arm=arm):
                r = self.data["public-v2"][arm]
                self.assertEqual(
                    (
                        r["completed"],
                        r["answerable"],
                        r["hard_completed"],
                        r["scope"],
                        r["lookup_passed"],
                    ),
                    (36, 24, 10, 2, 2),
                )
                self.assertEqual(
                    (r["hit5"], r["support5"], r["hard_false_accept"]),
                    (hit, support, false),
                )

    def test_fusion_funnel(self):
        r = self.data["public-v2"]["fusion"]
        self.assertEqual(
            (r["zh_vector_hit20"], r["zh_hit5"], r["zh_support5"]), (22, 14, 7)
        )
        self.assertEqual(r["slices"]["multiple"]["support5"], 2)
        self.assertEqual(
            r["outcomes"],
            {
                "empty": ["b01", "b02", "b11", "b18", "b22"],
                "incomplete_top5": ["b06", "b15", "b21"],
                "insufficient_excerpt": [
                    "b05",
                    "b07",
                    "b08",
                    "b09",
                    "b13",
                    "b16",
                    "b20",
                ],
                "supported": [
                    "b03",
                    "b04",
                    "b10",
                    "b12",
                    "b14",
                    "b17",
                    "b19",
                    "x03",
                    "x04",
                ],
            },
        )

    def test_section12_outage(self):
        for version in ("original", "candidate"):
            reports = self.data["section12"][version]
            r = reports["fusion"]
            self.assertEqual((r["attempted"], r["completed"]), (7, 0))
            self.assertEqual(r["errors"], {"embedding_unavailable": 7})
            self.assertFalse(r["evaluable"])
            self.assertIsNone(r["slices"])
            self.assertEqual(reports["rules_items"]["completed"], 7)

    def test_alternatives_require_location_and_complete_excerpt_in_first_five(self):
        a = ["X", "cause", 1, "first"]
        b = ["Y", "cause", 2, "second"]
        c = ["Y", "cause", 3, "alternative"]
        groups = [[a], [b, c]]
        self.assertEqual(visible_rank(groups, [a, c]), 2)
        self.assertIsNone(visible_rank(groups, [a, [*b[:3], "secon"]]))
        self.assertIsNone(visible_rank(groups, [a, [*c[:3], "second"]]))
        self.assertIsNone(visible_rank(groups, [a] * 5 + [b]))

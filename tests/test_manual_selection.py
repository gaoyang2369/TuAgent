"""Exercise candidate, filtering and visible-output boundaries on synthetic pages."""

import json
import tempfile
import unittest
from pathlib import Path

from test_manual import descriptor
from test_manual_evidence import G120, fixture
from tuagent import ToolCall, ToolExecutor, ToolRegistry
from tuagent.manual import register_manual_tools
from tuagent.manual.index import write_index
from tuagent.manual.parser import Passage


class SelectionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.index = Path(tmp.name)
        self.first = "Phase failure on the left test bench."
        self.second = "Phase failure on the right test bench."
        self.long = "Phase failure " + "sample " * 24 + "ends here."
        entries = [
            fixture(
                "F00041",
                "Left bench",
                10,
                *(Passage("cause", 11, self.first) for _ in range(5)),
                Passage("remedy", 12, self.long),
            ),
            fixture("A00042", "Right bench", 13, Passage("cause", 14, self.second)),
        ]
        write_index(self.index, descriptor(), "a" * 64, 10, 14, entries)

    async def invoke(self, mode, query=None, **kwargs):
        registry = ToolRegistry()
        register_manual_tools(
            registry, index_dir=self.index, mode=mode, trace_candidates=True
        )
        args = {**G120, "edition": "fixture-1", **kwargs}
        if query is None:
            tool = "lookup_drive_code"
            del args["limit"]
        else:
            tool = "search_manual"
            args["query"] = query
        result = await ToolExecutor(registry).execute(
            ToolCall("test", tool, json.dumps(args))
        )
        self.assertFalse(result.is_error, result.content)
        return json.loads(result.content), result.details.get("ranking_diagnostics", {})

    async def test_duplicates_fill_five_before_later_code(self):
        for mode in ("hybrid_concepts", "evidence_rules"):
            payload, trace = await self.invoke(mode, "phase failure 原因")
            ranked = trace["rules"][0]
            self.assertEqual(
                [item["code"] for item in ranked[:6]], ["F00041"] * 5 + ["A00042"]
            )
            visible = [hit["passage_id"] for hit in payload["hits"]]
            self.assertEqual(visible, [item["passage_id"] for item in ranked[:5]])
            self.assertEqual(len(set(visible)), 5)
            if mode == "evidence_rules":
                self.assertEqual(trace["decisions"][5]["decision"], "accepted")
                self.assertEqual(
                    trace["decisions"][6]["decision"], "wrong_passage_type"
                )

    async def test_comparison_preserves_both_pages_and_exact_title(self):
        for mode in ("hybrid_concepts", "evidence_rules"):
            response, _ = await self.invoke(
                mode, "比较 F00041 和 A00042 的 phase failure 原因", limit=2
            )
            self.assertEqual(
                [
                    (h["code"], h["reference"]["pdf_page"], h["excerpt"])
                    for h in response["hits"]
                ],
                [("F00041", 11, self.first), ("A00042", 14, self.second)],
            )
            exact, _ = await self.invoke(mode, code="f00041")
            self.assertEqual(exact["meaning"], "Left bench")
            self.assertEqual(exact["reference"]["pdf_page"], 10)
            self.assertEqual(exact["reference"]["edition"], "fixture-1")
            self.assertEqual(exact["passage_pages"]["cause"], [11])
            wrong, _ = await self.invoke(mode, code="F00041", edition="other")
            self.assertEqual(wrong["status"], "version_not_applicable")
            missing, _ = await self.invoke(mode, "比较 F00041 和 A99999 的原因")
            self.assertEqual(missing["status"], "no_results")
            self.assertEqual(missing["hits"], [])

    async def test_long_item_is_clipped_or_rejected_on_its_own_page(self):
        query = "F00041 phase failure 排查"
        default, _ = await self.invoke("hybrid_concepts", query)
        hit = default["hits"][0]
        self.assertEqual(hit["reference"]["pdf_page"], 12)
        self.assertEqual(hit["excerpt"], " ".join(self.long.split()[:24]) + "…")
        filtered, trace = await self.invoke("evidence_rules", query)
        self.assertEqual(filtered["status"], "no_results")
        self.assertEqual(trace["decisions"][0]["decision"], "no_complete_answer_item")

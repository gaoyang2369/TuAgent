import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.diagnosis_eval.fixtures import Snapshot, build_index, load
from tests.diagnosis_eval.masking import TABLES, MaskedProvider, MaskingError
from tests.diagnosis_eval.smoke import answer, archive_steps, batch, call, views
from tests.fakes import ScriptedModel
from tuagent.diagnosis import build_diagnosis_agent, tool_receipts
from tuagent.model import ModelRequest, ModelToolResult
from tuagent.telemetry.contracts import WindowArgs


class MaskingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.task = next(t for t in load("tasks_v1.json") if t["task_id"] == "J01")
        self.table = self.task["default_source"]
        self.window = self.task["window"]
        self.index = Path(self.enterContext(TemporaryDirectory()))
        build_index(self.index)

    async def run_trial(self, model, seed, prompt="刚才有跳闸吗？"):
        provider = MaskedProvider(model, self.table, seed=seed)
        source = Snapshot()
        agent = build_diagnosis_agent(
            provider,
            self.index,
            source=source,
            clock_ms=lambda: source.clock_ms,
            window=WindowArgs(table_name=self.table, **self.window),
            allowed_sources=[self.table],
        )
        result = await agent.run(prompt)
        for request in model.requests:
            for table in TABLES:
                self.assertNotIn(table, repr(request))
            self.assertNotIn("3# 变频电机", repr(request))
        return provider, result, tool_receipts(agent.history)

    async def test_archive_under_permutation(self):
        aliases = set()
        for seed in (1, 2):
            alias = MaskedProvider(None, self.table, seed=seed).alias
            aliases.add(alias)
            model = ScriptedModel(
                *archive_steps(
                    {"table_name": alias, **self.window},
                    "F30002",
                    {"device_series": "SINAMICS G120", "code": "F30002"},
                    self.task["prompt"],
                )
            )
            provider, result, receipts = await self.run_trial(
                model, seed, self.task["prompt"]
            )
            self.assertFalse(provider.rejected)
            self.assertEqual(result.status, "completed")
            self.assertIn("804 V", result.text)
            self.assertEqual(receipts[-1]["result"]["status"], "accepted")
            record = receipts[-1]["result"]["record"]
            self.assertTrue(
                record["events"][0]["event_ref"].startswith(self.table + "/")
            )
            self.assertEqual(record["table_name"], self.table)
            first = model.requests[0]
            for tool in first.tools:
                field = tool.parameters["properties"].get("table_name")
                if field:
                    self.assertEqual(field["enum"], [alias])
        self.assertEqual(len(aliases), 2)

    async def test_opaque_cursor_roundtrip_and_new_session(self):
        pages = []

        def read(req):
            name = next(
                t.parameters["properties"]["table_name"]["enum"][0]
                for t in req.tools
                if t.name == "query_telemetry"
            )
            extra = (
                self.window
                if not pages
                else {"cursor": pages[0]["page"]["next_cursor"]}
            )
            return batch(
                call(
                    "query_telemetry",
                    dict(
                        table_name=name,
                        mode="window",
                        limit=2,
                        fields=["dc_voltage"],
                        **extra,
                    ),
                    f"page{len(pages)}",
                )
            )

        def advance(req):
            pages.append(views(req)[f"page{len(pages)}"])
            return read(req) if len(pages) == 1 else answer("完成")

        model = ScriptedModel(read, advance, advance)
        provider, result, receipts = await self.run_trial(model, 9)
        self.assertEqual(result.status, "completed")
        self.assertNotIn("F30002", repr(model.requests[0]))
        self.assertNotEqual(pages[0]["data"][0]["id"], pages[1]["data"][0]["id"])
        raw = receipts[0]["result"]["page"]["next_cursor"]
        self.assertNotIn(raw, repr(model.requests))
        cursor = pages[0]["page"]["next_cursor"]
        other = MaskedProvider(None, self.table, seed=9)
        for params in ({"cursor": cursor}, {"ref": pages[0]["data"][0]["ref"]}):
            with self.assertRaises(MaskingError):
                other.restore_call(call("query_telemetry", params))
        for params in ({"cursor": raw}, {"ref": cursor}, {"event_ref": "fake"}):
            with self.assertRaises(MaskingError):
                provider.restore_call(call("submit_diagnosis_record", params))

    async def test_reject_wrong_device_before_tool_execution(self):
        for name in ("unit_00000", "sim_normal", self.table):
            model = ScriptedModel(batch(call("query_telemetry", {"table_name": name})))
            provider, result, receipts = await self.run_trial(model, 9)
            self.assertTrue(provider.rejected)
            self.assertFalse(receipts)
            self.assertEqual(result.status, "failed")

    def test_errors_and_invalid_projections(self):
        provider = MaskedProvider(None, self.table, seed=2)

        def project(text):
            message = ModelToolResult("a", text, True)
            return provider.project(ModelRequest("", (message,), ()))

        self.assertNotIn(self.table, repr(project("bad source " + self.table)))
        for value in ('{"next_cursor": "abc', "unexpected sim_normal"):
            with self.assertRaises(MaskingError):
                project(value)

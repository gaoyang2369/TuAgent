import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fakes import ScriptedModel
from test_manual import FIXTURE_PAGES, descriptor
from test_telemetry import BASE, OVERVOLTAGE, MemorySource, sample
from tuagent import (
    Agent,
    AssistantMessage,
    JsonlSessionStore,
    ModelReply,
    ModelRequest,
    ModelToolResult,
    ToolCall,
)
from tuagent.diagnosis import (
    DiagnosisRecord,
    build_diagnosis_agent,
    render_diagnosis_markdown,
    tool_receipts,
    verify_diagnosis_record,
)
from tuagent.diagnosis.types import Receipt
from tuagent.diagnosis.record import _matches
from tuagent.manual.index import write_index
from tuagent.manual.parser import parse_pages
from tuagent.telemetry.contracts import PROFILE, WindowArgs
from tuagent.telemetry.data import beijing

T = BASE + 3000
END = BASE + 6000
WINDOW = {"table_name": OVERVOLTAGE, "start_ms": BASE, "end_ms": END}
ROOT = f"{OVERVOLTAGE}/{PROFILE}"


def call(name: str, /, **args: Any) -> ToolCall:
    return ToolCall(name, name, json.dumps(args, ensure_ascii=False))


def batch(*calls: ToolCall) -> ModelReply:
    return ModelReply(AssistantMessage(tool_calls=calls), "tool_calls")


def payload(request: ModelRequest) -> dict[str, Any]:
    last = request.messages[-1]
    assert isinstance(last, ModelToolResult)
    return json.loads(last.content)


def claim_record() -> DiagnosisRecord:
    return DiagnosisRecord.model_validate(
        {
            "subject_type": "fault",
            "title": "母线电压诊断",
            "summary": "观测到过压触发。",
            "table_name": OVERVOLTAGE,
            "profile_version": PROFILE,
            "requested_range_beijing": f"[{beijing(BASE)}, {beijing(END)})",
            "coverage_summary": "两点可用",
            "events": [
                {
                    "event_ref": f"{ROOT}/fault_code/F30002/{T}/2",
                    "code": "F30002",
                    "code_field": "fault_code",
                    "trigger_beijing": beijing(T),
                    "new_trigger_count": 1,
                    "note": "窗内确认触发",
                }
            ],
            "telemetry_claims": [
                {
                    "ref": f"{ROOT}/point/{T}/2",
                    "field": "dc_voltage",
                    "value": 800,
                    "unit": "V",
                    "time_beijing": beijing(T),
                    "note": "触发点",
                },
                {
                    "ref": f"{ROOT}/bucket/{BASE}/{END}",
                    "field": "dc_voltage",
                    "metric": "mean",
                    "value": 675,
                    "unit": "V",
                    "time_beijing": beijing(BASE),
                    "note": "桶均值",
                },
            ],
            "manual_causes": [
                {
                    "code": "F30002",
                    "document_number": "TUAGENT-SYNTHETIC",
                    "edition": "fixture-1",
                    "pdf_page": 11,
                    "applicability_status": "candidate_only",
                    "quote": "motor regenerates energy",
                    "assessment": "需结合功率核实",
                }
            ],
            "pending_checks": ["核对减速过程"],
            "limitations": ["未独立核验模型文件"],
        }
    )


def reads() -> tuple[ToolCall, ...]:
    scope = {"code": "F30002", "device_series": "G120_SIM"}
    return (
        call("query_telemetry", **WINDOW, fields=["dc_voltage"], mode="window"),
        call("summarize_telemetry", **WINDOW, fields=["dc_voltage"], bucket_seconds=6),
        call("find_code_events", **WINDOW),
        call("lookup_drive_code", **scope),
        call("search_manual", **scope, query="原因"),
    )


class RecordTests(unittest.IsolatedAsyncioTestCase):
    def test_markdown_aliases_status_and_duration_display_preserve_record(self) -> None:
        record = claim_record()
        record.title = f"{OVERVOLTAGE} 诊断"
        record.summary = "根据 g120_sim_v1 统计。设备sim_unmapped出现异常。"
        record.telemetry_claims[0].value = 566493000.0
        record.telemetry_claims[0].unit = "ms"
        record.telemetry_claims[0].metric = "total_ms"
        original = record.model_dump_json()
        aliases = {OVERVOLTAGE: "主线电机"}
        markdown = render_diagnosis_markdown(record, aliases)
        self.assertIn("主线电机", markdown)
        self.assertIn("参考手册", markdown)
        self.assertIn("157.359 h", markdown)
        self.assertIn("设备目标设备出现异常", markdown)
        for text in ("sim_", "g120_sim_v1", "candidate_only", "566493000", "total_ms"):
            self.assertNotIn(text, markdown)
        self.assertEqual(record.model_dump_json(), original)
        self.assertEqual(aliases, {OVERVOLTAGE: "主线电机"})

    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.index = Path(tmp.name) / "index"
        write_index(
            self.index, descriptor(), "a" * 64, 10, 12, parse_pages(FIXTURE_PAGES)
        )
        self.source = MemorySource()
        self.source.data[OVERVOLTAGE] = [
            sample(0, status="RUNNING", dc_voltage=550),
            sample(1, status="FAULT", dc_voltage=800, fault_code="F30002"),
        ]

    def agent(self, model: ScriptedModel) -> Agent:
        return build_diagnosis_agent(
            model,
            self.index,
            window=WindowArgs.model_validate(WINDOW),
            source=self.source,
            clock_ms=lambda: END,
        )

    async def receipts(self, *calls: ToolCall) -> list[Receipt]:
        agent = self.agent(
            ScriptedModel(batch(*calls), ModelReply(AssistantMessage("完成")))
        )
        await agent.run("取证")
        return tool_receipts(agent.history)

    def test_submit_tool_schema_describes_metric_and_manual_quote(self) -> None:
        tools = self.agent(ScriptedModel()).tool_executor().declarations()
        submit = next(tool for tool in tools if tool.name == "submit_diagnosis_record")
        definitions = submit.parameters["$defs"]
        metric = definitions["TelemetryClaim"]["properties"]["metric"]["description"]
        for term in ("query_telemetry", "省略", "null", "summarize_telemetry", "min", "max", "mean",
                     "rate_per_second", "total_ms", "longest_continuous_ms", "summarize_device_health", "latest"):
            self.assertIn(term, metric)
        quote = definitions["ManualCauseClaim"]["properties"]["quote"]["description"]
        for term in ("search_manual", "kind='cause'", "excerpt", "逐字子串",
                     "diagnostic_value", "r0949", "remedy", "cross_reference"):
            self.assertIn(term, quote)

    async def test_default_context_preserves_early_telemetry_receipt(self) -> None:
        self.source.data[OVERVOLTAGE] = [
            sample(i, timestamp=str(T - (99 - i) * 3000), dc_voltage=800.0 if i == 99 else 550.0)
            for i in range(100)
        ]
        query = {"table_name": OVERVOLTAGE, "fields": ["dc_voltage"]}
        recent = batch(call("query_telemetry", **query, limit=1))
        model = ScriptedModel(
            batch(call("query_telemetry", **query, limit=100)),
            *([recent] * 8),
            ModelReply(AssistantMessage("完成")),
        )
        self.assertEqual((await self.agent(model).run("核查触发点")).status, "completed")
        receipt = model.requests[1].messages[-1]
        self.assertIsInstance(receipt, ModelToolResult)
        self.assertGreater(len(receipt.content.encode("utf-8")), 15 * 1024)
        self.assertEqual(json.loads(receipt.content)["data"][-1]["values"]["dc_voltage"], 800.0)
        self.assertEqual(model.requests[-1].messages[2], receipt)

    async def test_claims_require_matching_source_value_time_field_unit_and_manual(
        self,
    ) -> None:
        receipts = await self.receipts(*reads())
        record = claim_record()
        self.assertEqual(verify_diagnosis_record(record, receipts), [])
        for group, i, key, bad in (
            ("events", 0, "code_field", "alarm_code"),
            ("events", 0, "trigger_beijing", beijing(BASE)),
            ("events", 0, "new_trigger_count", 2),
            ("events", 0, "event_ref", "unknown"),
            ("telemetry_claims", 0, "unit", "kV"),
            ("telemetry_claims", 0, "value", 801),
            ("telemetry_claims", 0, "time_beijing", beijing(BASE)),
            ("telemetry_claims", 0, "ref", "unread"),
            ("telemetry_claims", 1, "field", "motor_temp"),
            ("telemetry_claims", 1, "metric", "max"),
            ("manual_causes", 0, "pdf_page", 12),
            ("manual_causes", 0, "quote", "invented sentence"),
            ("manual_causes", 0, "edition", "unknown"),
            ("manual_causes", 0, "applicability_status", "document_scope_only"),
        ):
            with self.subTest(group=group, key=key):
                altered = record.model_dump()
                altered[group][i][key] = bad
                errors = verify_diagnosis_record(
                    DiagnosisRecord.model_validate(altered), receipts
                )
                self.assertEqual(len(errors), 1, errors)
                if key in (
                    "value",
                    "unit",
                    "quote",
                    "pdf_page",
                    "code_field",
                    "new_trigger_count",
                    "time_beijing",
                ):
                    self.assertIn(key, errors[0])
        receipts[0]["is_error"] = True
        self.assertIn("ref", verify_diagnosis_record(record, receipts)[0])
        receipts[0]["is_error"] = False
        receipts[0]["result"]["data"][1]["valid"]["dc_voltage"] = False
        self.assertIn("ref", verify_diagnosis_record(record, receipts)[0])
        self.assertTrue(
            verify_diagnosis_record(
                record.model_copy(update={"table_name": "sim_normal"}), receipts
            )
        )

    async def test_health_points_and_latest_event_are_verifiable(self) -> None:
        receipts = await self.receipts(
            call("summarize_device_health", **WINDOW, signals=["dc_voltage"])
        )
        record = claim_record()
        record.manual_causes.clear()
        record.telemetry_claims = [
            record.telemetry_claims[0].model_copy(
                update={"metric": "max", "value": 800.0000001}
            )
        ]
        self.assertEqual(verify_diagnosis_record(record, receipts), [])
        record.telemetry_claims[0].value = 999.0
        self.assertIn("value", verify_diagnosis_record(record, receipts)[0])

    async def test_health_mean_window_ref_and_legacy_receipts(self) -> None:
        receipts = await self.receipts(
            call("summarize_device_health", **WINDOW, signals=["dc_voltage"])
        )
        data = receipts[0]["result"]
        stats = data["signal_stats"]["dc_voltage"]
        record = claim_record()
        record.manual_causes.clear()
        record.telemetry_claims = [record.telemetry_claims[1].model_copy(update={
            "ref": stats["ref"], "value": 675.4,
            "time_beijing": beijing(BASE).replace("T", " ").replace(".000+08:00", ""),
        })]
        self.assertEqual(verify_diagnosis_record(record, receipts), [])
        record.telemetry_claims[0].time_beijing = record.requested_range_beijing.replace(".000", "")
        self.assertEqual(verify_diagnosis_record(record, receipts), [])
        good = record.model_dump()
        for key, value in (
            ("value", 676.0), ("ref", "invented/window/ref"), ("metric", "max"),
            ("time_beijing", beijing(BASE + 1)), ("unit", "kV"), ("field", "motor_temp"),
        ):
            with self.subTest(key=key):
                changed = DiagnosisRecord.model_validate(good)
                setattr(changed.telemetry_claims[0], key, value)
                self.assertTrue(verify_diagnosis_record(changed, receipts))
        # Historical health output had no aggregate ref; only actually returned refs qualify.
        del stats["ref"]
        record.telemetry_claims[0].ref = stats["max"]["ref"]
        self.assertEqual(verify_diagnosis_record(record, receipts), [])

    async def test_iso_normalization_for_points_events_and_millisecond_mismatch(self) -> None:
        receipts = await self.receipts(*reads())
        record = claim_record()
        for claim in record.telemetry_claims:
            claim.time_beijing = claim.time_beijing.replace(".000", "").replace("T", " ")
        record.events[0].trigger_beijing = beijing(T).replace(".000+08:00", "")
        self.assertEqual(verify_diagnosis_record(record, receipts), [])
        for changed_time in (beijing(T + 1), beijing(T).replace("+08:00", "+07:00"), "not ISO"):
            with self.subTest(changed_time=changed_time):
                record.telemetry_claims[0].time_beijing = changed_time
                self.assertIn("time_beijing", verify_diagnosis_record(record, receipts)[0])

    def test_rounding_tolerance_only_applies_to_derived_metrics(self) -> None:
        for metric, observed, good, bad in (
            ("mean", 123.4567, 123.46, 124.0),
            ("rate_per_second", -0.0067, -0.01, -0.03),
            ("mean", 0.0, 0.009, 0.011),
            (None, 800, 800.00009, 800.001),
            ("max", 800, 800.00009, 800.001),
            ("latest", 800, 800.00009, 800.001),
        ):
            with self.subTest(metric=metric, observed=observed):
                self.assertTrue(_matches("value", good, observed, metric=metric))
                self.assertFalse(_matches("value", bad, observed, metric=metric))
        self.assertFalse(_matches("time_beijing", "2026-12-01", "2026-12-01T00:00:00+08:00"))
        self.assertFalse(_matches("time_beijing", "broken", ("also broken",)))
        self.assertTrue(_matches("time_beijing", "2026-12-01 00:00:00.123", "2026-12-01T00:00:00.123+08:00"))
        self.assertFalse(_matches("time_beijing", "2026-12-01 00:00:00.124", "2026-12-01T00:00:00.123+08:00"))

    async def test_rate_rounding_keeps_metric_source_and_unit_checks(self) -> None:
        receipts = await self.receipts(
            call("summarize_telemetry", **WINDOW, fields=["dc_voltage"], bucket_seconds=6,
                 metrics=["rate"])
        )
        record = claim_record()
        record.manual_causes.clear()
        record.events.clear()
        record.telemetry_claims = [record.telemetry_claims[1].model_copy(update={
            "metric": "rate_per_second", "value": 83.33, "unit": "V/s",
        })]
        self.assertEqual(verify_diagnosis_record(record, receipts), [])
        for key, value in (("value", 84.0), ("metric", "mean"), ("unit", "V"), ("ref", "fake")):
            changed = record.model_copy(deep=True)
            setattr(changed.telemetry_claims[0], key, value)
            self.assertTrue(verify_diagnosis_record(changed, receipts))

    async def test_model_corrects_submission_and_reuses_saved_evidence(self) -> None:
        record = claim_record()
        bad = record.model_dump()
        bad["telemetry_claims"][0]["value"] = 900
        good_submit = batch(call("submit_diagnosis_record", **record.model_dump()))

        def collect(request: ModelRequest) -> ModelReply:
            self.assertIn("submit_diagnosis_record", payload(request)["instructions"])
            # Submission in the same tool batch must see all earlier reads.
            return batch(*reads(), call("submit_diagnosis_record", **bad))

        def correct(request: ModelRequest) -> ModelReply:
            rejection = payload(request)
            self.assertEqual(rejection["status"], "evidence_mismatch")
            self.assertIn("value", rejection["errors"][0])
            return good_submit

        def publish(request: ModelRequest) -> ModelReply:
            accepted = payload(request)
            self.assertEqual(accepted["status"], "accepted")
            self.assertEqual(accepted["record"], record.model_dump())
            return ModelReply(AssistantMessage(accepted["markdown"]))

        model = ScriptedModel(
            batch(call("load_skill", name="diagnostic-report")),
            collect,
            correct,
            publish,
        )
        agent = self.agent(model)
        self.assertEqual(len(agent.tool_executor().declarations()), 10)
        self.assertFalse(agent.tool_executor().is_read_only("submit_diagnosis_record"))
        result = await agent.run("生成诊断报告")
        self.assertEqual(result.text, render_diagnosis_markdown(record))
        self.assertIn("3# 变频电机", result.text or "")
        for internal in ("sim_", "g120_sim_v1", "candidate_only"):
            self.assertNotIn(internal, result.text or "")
        self.assertIn("PDF 第 11 页", result.text or "")
        store = JsonlSessionStore(self.index.parent / "session.jsonl")
        store.save(agent.history)
        resumed_model = ScriptedModel(good_submit, publish)
        restored = build_diagnosis_agent(
            resumed_model, self.index, history=store.load()
        )
        followup = await restored.run("依据刚才的证据再出一份报告")
        self.assertEqual(followup.text, result.text)
        self.assertEqual(
            [r["tool"] for r in tool_receipts(followup.messages)],
            ["submit_diagnosis_record"],
        )

    async def test_operational_report_from_skill_and_live_summary(self) -> None:
        def read(request: ModelRequest) -> ModelReply:
            self.assertIn("summarize_device_health", payload(request)["instructions"])
            return batch(
                call(
                    "summarize_device_health",
                    table_name=OVERVOLTAGE,
                    last_seconds=6,
                    signals=["dc_voltage"],
                )
            )

        def report(request: ModelRequest) -> ModelReply:
            data = payload(request)
            peak = data["signal_stats"]["dc_voltage"]["max"]
            return ModelReply(
                AssistantMessage(
                    f"# 运行概况\n故障 {data['fault_summary']['new_trigger_count']} 次，"
                    f"峰值 {peak['value']} V（{peak['ref']}），覆盖 {data['coverage']['points']} 点。"
                )
            )

        model = ScriptedModel(
            batch(call("load_skill", name="operational-report")), read, report
        )
        result = await self.agent(model).run("实时运行概览")
        self.assertEqual(result.status, "completed")
        self.assertIn(
            f"故障 1 次，峰值 800.0 V（{ROOT}/point/{T}/2），覆盖 2 点",
            result.text or "",
        )

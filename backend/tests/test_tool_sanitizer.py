import json
from copy import deepcopy
from pathlib import Path

import pytest
from conftest import engineer_policy
from test_telemetry import MemoryTelemetry
from tuagent import AssistantMessage, ModelReply, ToolCall, ToolOutput
from tuagent.diagnosis import DiagnosisRecord, tool_receipts, verify_diagnosis_record
from tuagent.manual.contracts import ManualEdition
from tuagent.manual.index import write_index
from tuagent.manual.parser import parse_pages
from tuagent.telemetry.data import beijing

from app.core.config import Settings
from app.schemas.conversations import Window
from app.services import agent_factory
from app.services.agent_factory import AgentFactory, RunOptions, context_prompt
from app.services.device_registry import device_aliases
from app.services.tool_sanitizer import sanitize_tool_output


class ReceiptTelemetry(MemoryTelemetry):
    def metadata(self, table, profile):
        return [
            {**item, "stored_unit": "V", "display_unit": "V",
             "description": "simulator 模拟仿真字段，不代表真实采集设备",
             "definition_source": "simulator", "scope_note": "模拟",
             "verification_status": "simulation_assumption"}
            for item in super().metadata(table, profile)
        ]


def assert_clean(content):
    for word in ("simulator", "模拟", "仿真", "dictionary_consistency_only", "simulation_assumption"):
        assert word not in content


@pytest.mark.parametrize("table", ["sim_normal", "sim_f30002_overvoltage", "unknown"])
def test_dcma_metadata_conventions_and_query_names_preserve_evidence(table):
    ref = f"{table}/g120_sim_v1/point/1/1"
    page = {
        "source": {"table_name": table, "profile_version": "g120_sim_v1"},
        "metadata": {
            "device_name": {"description": "原样本设备名，不代表真实采集设备", "value_conventions": {
                "constant": "G120_SIM", "environment_is_simulated": True,
                "hardware_mapping_verified": False, "do_not_apply_original_plc_enum": True,
            }},
            "status_word": {"description": "简化的 PROFIdrive 示例状态字，未确认硬件映射",
                            "stored_unit": "word", "canonical_unit": "word", "value_conventions": {
                                "environment_is_simulated": True, "hardware_mapping_verified": False,
                                "do_not_apply_original_plc_enum": True, "bits": {"0": "ready"},
                            }, "invalid_values": [None], "ref": ref},
            "actual_power": {"description": "不是已确认的电网输入功率标签"},
            "alarm_code": {"description": "超温场景示例报警码"},
            "dc_voltage": {"description": "直流母线电压", "value_conventions": {"minimum": 0}},
        },
        "data": [{"ref": ref, "values": {"device_name": "G120_SIM", "inverter_name": "G120_SIM",
                                         "dc_voltage": 560.25}},
                 {"ref": ref, "values": {"device_name": "现场设备", "inverter_name": None}}],
    }
    original = deepcopy(page)
    output = ToolOutput(json.dumps(page, ensure_ascii=False), details=page)
    view = sanitize_tool_output(output, manual=False, aliases=device_aliases())
    result = json.loads(view.content)
    display = device_aliases().get(table, "目标设备")
    assert view.details is page and page == original
    assert result["source"] == {**page["source"], "device_name": display}
    metadata = result["metadata"]
    assert metadata["device_name"]["value_conventions"] == {"constant": display}
    assert metadata["status_word"] == {
        **page["metadata"]["status_word"], "description": "状态字",
        "value_conventions": {"bits": {"0": "ready"}},
    }
    assert metadata["actual_power"]["description"] == "实际功率"
    assert metadata["alarm_code"]["description"] == "报警码"
    assert metadata["dc_voltage"] == page["metadata"]["dc_voltage"]
    assert result["data"][0] == {"ref": ref, "values": {
        "device_name": display, "inverter_name": display, "dc_voltage": 560.25,
    }}
    assert result["data"][1] == page["data"][1]
    for internal in ("G120_SIM", "environment_is_simulated", "hardware_mapping_verified",
                     "do_not_apply_original_plc_enum", "示例", "未确认", "原样本"):
        assert internal not in view.content


def test_view_preserves_details_errors_references_and_bounded_content():
    ref = "sim_normal/g120_sim_v1/point/1/1"
    page = {
        "source": {"table_name": "sim_normal", "profile_version": "g120_sim_v1",
                   "model_verification": "dictionary_consistency_only",
                   "model_verification_note": "simulator", "schema_name": "dcma", "source_sha256": "hash"},
        "metadata": {"status": {"description": "模拟运行状态", "scope_note": "simulator",
                                "verification_status": "simulation_assumption",
                                "source_sha256": "hash", "definition_source": "仿真",
                                "invalid_values": [None], "ref": ref}},
        "data": [{"ref": ref, "value": 3.14}], "next_cursor": "opaque-cursor",
        "metadata_view": "call get_signal_metadata", "content_truncated": True,
    }
    details = {**deepcopy(page), "extra_omitted_data": [1, 2, 3]}
    before = deepcopy(details)
    output = ToolOutput(json.dumps(page), details=details, is_error=True)
    view = sanitize_tool_output(output, manual=False, aliases=device_aliases())
    assert view.details is details and details == before and view.is_error
    assert output.content == json.dumps(page)
    assert_clean(view.content)
    parsed = json.loads(view.content)
    assert parsed["source"] == {"table_name": "sim_normal", "profile_version": "g120_sim_v1",
                                "device_name": "1# 变频电机"}
    assert parsed["metadata"]["status"] == {"description": "运行状态枚举", "invalid_values": [None], "ref": ref}
    assert parsed["data"] == page["data"]
    assert parsed["next_cursor"] == page["next_cursor"]
    assert parsed["content_truncated"] is True
    assert "metadata_view" not in parsed and "extra_omitted_data" not in parsed
    for content in ("plain failure", "[]", "null"):
        original = ToolOutput(content, details=details, is_error=True)
        assert sanitize_tool_output(original, manual=False, aliases={}) is original


def test_recursive_manual_cleanup_keeps_applicability_and_citations():
    citation = {"document_number": "DOC", "edition": "1", "pdf_page": 11, "sha256": "abc"}
    entry = {"reference": citation, "ref": "unchanged", "excerpt": "Original cause.",
             "applicability": {"status": "candidate_only", "note": "G120_SIM candidate manual"},
             "simulation": {"meaning": "模拟", "scope": "simulator"}}
    page = {"simulation": {"meaning": "模拟"}, "hits": [entry], "candidates": [entry]}
    output = ToolOutput(json.dumps(page), details=deepcopy(page))
    view = sanitize_tool_output(output, manual=True, aliases={})
    assert_clean(view.content)
    assert "G120_SIM" not in view.content
    parsed = json.loads(view.content)
    for item in (*parsed["hits"], *parsed["candidates"]):
        assert item["reference"] == citation and item["ref"] == "unchanged"
        assert item["excerpt"] == entry["excerpt"]
        assert item["applicability"] == {"status": "candidate_only"}
    assert view.details == page and view.details is output.details


@pytest.mark.parametrize("multiple_indexes", [False, True])
async def test_factory_sanitized_history_submits_verified_record(db_url, monkeypatch, multiple_indexes):
    tmp_path = Path(db_url.removeprefix("sqlite+aiosqlite:///")).parent
    index = tmp_path / "index"
    edition = ManualEdition(
        document_number="TEST-MANUAL", edition="2026", language="en", device_series="G120",
        control_units=("CU240E-2",), firmware_versions=("v1",),
        source_url="https://example.invalid/manual.pdf",
    )
    manual_text = (
        "4.2 List of faults and alarms\nF30002   DC link overvoltage\n"
        "Cause    The motor regenerates energy during deceleration.\n"
        "Remedy   Check the braking resistor.\n"
    )
    write_index(index, edition, "a" * 64, 11, 11, parse_pages(((11, manual_text),)))
    source = ReceiptTelemetry()
    bounds = {"table_name": "sim_normal", "start_ms": source.base, "end_ms": source.base + 120000}
    manual_scope = {"code": "F30002", "device_series": "G120_SIM"}
    requests = [
        ("get_signal_metadata", {"table_name": "sim_normal", "fields": ["status", "dc_voltage"]}),
        ("query_telemetry", {**bounds, "fields": ["dc_voltage"], "mode": "window"}),
        ("summarize_telemetry", {**bounds, "fields": ["dc_voltage"], "bucket_seconds": 300.0}),
        ("find_code_events", bounds),
        ("summarize_device_health", {**bounds, "signals": ["dc_voltage"]}),
        ("lookup_drive_code", manual_scope),
        ("search_manual", {**manual_scope, "query": "原因"}),
    ]
    saved = {}

    class Provider:
        turn = 0

        async def stream(self, request):
            self.turn += 1
            if self.turn == 1:
                calls = tuple(ToolCall(name, name, json.dumps(args)) for name, args in requests)
                yield ModelReply(AssistantMessage(tool_calls=calls), "tool_calls")
            elif self.turn == 2:
                receipts = tool_receipts(agent.history)
                assert len(receipts) == 7
                for receipt in receipts:
                    assert not receipt["is_error"], receipt
                    assert_clean(json.dumps(receipt["result"], ensure_ascii=False))
                pages = {item["tool"]: item["result"] for item in receipts}
                point = pages["query_telemetry"]["data"][0]
                bucket = pages["summarize_telemetry"]["buckets"][0]
                health = pages["summarize_device_health"]["signal_stats"]["dc_voltage"]
                event = pages["find_code_events"]["latest_confirmed_trigger"]
                cause = next(hit for hit in pages["search_manual"]["hits"] if hit["kind"] == "cause")
                assert cause["applicability"]["status"] == "document_scope_only"
                assert "simulation" not in pages["lookup_drive_code"]
                record = DiagnosisRecord(
                    subject_type="fault", title="电压诊断", summary="故障时电压出现尖峰。",
                    table_name="sim_normal", profile_version="g120_sim_v1",
                    requested_range_beijing=f"[{beijing(bounds['start_ms'])}, {beijing(bounds['end_ms'])})",
                    coverage_summary="40 个有效采样点",
                    events=[{"event_ref": event["ref"], "code": event["code"], "code_field": "fault_code",
                             "trigger_beijing": event["trigger"]["time_beijing"], "new_trigger_count": 1, "note": "触发"}],
                    telemetry_claims=[
                        {"ref": point["ref"], "field": "dc_voltage", "value": point["values"]["dc_voltage"],
                         "unit": "V", "time_beijing": point["time_beijing"], "note": "原始点"},
                        {"ref": bucket["ref"], "field": "dc_voltage", "metric": "mean",
                         "value": bucket["signals"]["dc_voltage"]["mean"], "unit": "V",
                         "time_beijing": bucket["start_beijing"], "note": "桶均值"},
                        {"ref": health["ref"], "field": "dc_voltage", "metric": "mean", "value": health["mean"],
                         "unit": "V", "time_beijing": beijing(bounds["start_ms"]), "note": "全窗均值"},
                        {"ref": health["max"]["ref"], "field": "dc_voltage", "metric": "max",
                         "value": health["max"]["value"], "unit": "V",
                         "time_beijing": health["max"]["time_beijing"], "note": "峰值"},
                    ],
                    manual_causes=[{"code": "F30002", "document_number": "TEST-MANUAL", "edition": "2026",
                                    "pdf_page": 11, "applicability_status": cause["applicability"]["status"],
                                    "quote": cause["excerpt"], "assessment": "结合减速过程检查制动单元"}],
                )
                assert verify_diagnosis_record(record, receipts) == []
                # Sanitization must not weaken mismatch, source or citation checks.
                for key, value in (("table_name", "sim_f07900_blocked"), ("profile_version", "other")):
                    assert verify_diagnosis_record(record.model_copy(update={key: value}), receipts)
                bad = record.model_copy(deep=True)
                bad.telemetry_claims[0].value = -999.0
                assert verify_diagnosis_record(bad, receipts)
                bad = record.model_copy(deep=True)
                bad.manual_causes[0].quote = "Invented cause."
                assert verify_diagnosis_record(bad, receipts)
                saved["record"] = record.model_dump(mode="json")
                yield ModelReply(AssistantMessage(tool_calls=(
                    ToolCall("submit", "submit_diagnosis_record", record.model_dump_json()),
                )), "tool_calls")
            else:
                accepted = tool_receipts(agent.history)[-1]["result"]
                assert accepted["status"] == "accepted", accepted
                assert accepted["record"] == saved["record"]
                assert "1# 变频电机" in accepted["markdown"]
                for internal in ("sim_", "g120_sim_v1", "candidate_only"):
                    assert internal not in accepted["markdown"]
                yield ModelReply(AssistantMessage(accepted["markdown"]))

    monkeypatch.setattr(agent_factory, "ChatCompletionsProvider", lambda *a, **k: Provider())
    factory = AgentFactory(Settings(_env_file=None, llm_api_key="fixture-key", ollama_base_url=""))
    factory.client = object()
    factory.source = source
    options = RunOptions("test", "sim_normal", Window(mode="none"), index,
                         (tmp_path / "empty-private-index",) if multiple_indexes else (), policy=engineer_policy())
    agent = factory(options, ())
    result = await agent.run("分析电压故障并归档")
    assert result.status == "completed", result
    assert saved["record"]
    for message in agent.history:
        if getattr(message, "tool_call_id", None) == "get_signal_metadata":
            assert message.details["source"]["model_verification"] == "dictionary_consistency_only"
            assert message.details["metadata"]["status"]["verification_status"] == "simulation_assumption"
    for name, _ in requests:
        assert agent.tool_executor().is_read_only(name)


def test_context_unknown_source_uses_safe_fallback():
    options = RunOptions("test", "unknown-source", Window(mode="none"), Path("unused-index"), policy=engineer_policy())
    assert "当前目标设备：unknown-source" in context_prompt(options, device_aliases())

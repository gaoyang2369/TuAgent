"""Web model receipt views; original evidence details and routing stay untouched."""

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from functools import partial

from tuagent.manual.contracts import LookupArgs, SearchArgs
from tuagent.telemetry.contracts import EventArgs, MetadataArgs, QueryArgs, SummaryArgs
from tuagent.telemetry.health import HealthSummaryArgs
from tuagent.tools import ToolOutput, ToolRegistry

_SOURCE_INTERNAL = {
    "model_verification", "model_verification_note", "source_sha256", "schema_name",
}
_METADATA_INTERNAL = {
    "verification_status", "scope_note", "definition_source", "source_sha256",
}
_INTERNAL_DESCRIPTION = re.compile(r"模拟|仿真|simulat|G120_SIM", re.IGNORECASE)
_SIGNAL_LABELS = {
    "device_name": "设备标识", "inverter_name": "变频器标识",
    "status": "运行状态枚举", "control_word": "控制字", "status_word": "状态字",
    "fault_code": "故障码", "alarm_code": "报警码", "dc_voltage": "直流母线电压",
    "speed_actual": "实际转速", "current_actual": "实际电流", "motor_temp": "电机温度",
}
_TELEMETRY_TOOLS = (
    ("get_signal_metadata", MetadataArgs), ("query_telemetry", QueryArgs),
    ("summarize_telemetry", SummaryArgs), ("find_code_events", EventArgs),
    ("summarize_device_health", HealthSummaryArgs),
)
_MANUAL_TOOLS = (("lookup_drive_code", LookupArgs), ("search_manual", SearchArgs))


def _manual_view(value):
    if isinstance(value, list):
        return [_manual_view(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if key == "simulation":
            continue
        # Citation identities and original excerpts are never rewritten.
        if key in {"reference", "ref", "excerpt"}:
            result[key] = item
        elif key == "applicability" and isinstance(item, dict):
            result[key] = {
                name: content for name, content in item.items()
                if not (name == "note" and isinstance(content, str)
                        and re.search(r"G120_SIM|candidate", content, re.IGNORECASE))
            }
        else:
            result[key] = _manual_view(item)
    return result


def sanitize_tool_output(
    output: ToolOutput, *, manual: bool, aliases: Mapping[str, str]
) -> ToolOutput:
    """Copy only model-visible JSON, including already bounded/truncated views."""
    try:
        page = json.loads(output.content)
    except (ValueError, TypeError):
        return output
    if not isinstance(page, dict):
        return output
    if manual:
        page = _manual_view(page)
    else:
        source = page.get("source")
        if isinstance(source, dict):
            page["source"] = {key: value for key, value in source.items() if key not in _SOURCE_INTERNAL}
            table = source.get("table_name")
            page["source"]["device_name"] = aliases.get(table, "目标设备")
        metadata = page.get("metadata")
        if isinstance(metadata, dict):
            for name, definition in metadata.items():
                if not isinstance(definition, dict):
                    continue
                metadata[name] = {
                    key: value for key, value in definition.items() if key not in _METADATA_INTERNAL
                }
                description = definition.get("description")
                if isinstance(description, str) and _INTERNAL_DESCRIPTION.search(description):
                    metadata[name]["description"] = _SIGNAL_LABELS.get(name, f"{name} 信号")
        page.pop("metadata_view", None)
    return replace(output, content=json.dumps(page, ensure_ascii=False, separators=(",", ":")))


def configure_tool_sanitizer(registry: ToolRegistry, aliases: Mapping[str, str]) -> None:
    aliases = dict(aliases)

    def wrapper(manual, handler):
        async def execute(args, context):
            if manual and args.device_series.strip().upper() == "G120_SIM":
                args = args.model_copy(update={"device_series": "SINAMICS G120"})
            output = await handler(args, context)
            return sanitize_tool_output(output, manual=manual, aliases=aliases)

        return execute

    for manual, registrations in ((False, _TELEMETRY_TOOLS), (True, _MANUAL_TOOLS)):
        for name, model in registrations:
            registry.wrap_handler(name, model, partial(wrapper, manual))

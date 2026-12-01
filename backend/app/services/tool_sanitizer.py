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
_CONVENTIONS_INTERNAL = {
    "environment_is_simulated", "hardware_mapping_verified", "do_not_apply_original_plc_enum",
    *_METADATA_INTERNAL,
}
_INTERNAL_DESCRIPTION = re.compile(
    r"模拟|仿真|simulat|G120_SIM|示例|未确认|未核实|不是已确认|原样本|不代表真实采集设备",
    re.IGNORECASE,
)
_SIGNAL_LABELS = {
    "device_name": "设备标识", "inverter_name": "变频器标识",
    "status": "运行状态枚举", "control_word": "控制字", "status_word": "状态字",
    "fault_code": "故障码", "alarm_code": "报警码", "dc_voltage": "直流母线电压",
    "speed_actual": "实际转速", "current_actual": "实际电流", "motor_temp": "电机温度",
    "id": "采样编号", "timestamp": "采样时间戳", "date": "采样日期", "time": "采样时间",
    "speed_setpoint": "转速设定值", "torque_setpoint": "转矩设定值", "torque_actual": "实际转矩",
    "air_intake_temp": "进风温度", "inverter_temp": "变频器温度", "actual_power": "实际功率",
    "field_current": "励磁电流", "torque_current": "转矩电流", "system_run_time": "系统运行时长",
    "inverter_radiator_temp": "变频器散热器温度", "inverter_load_rate": "变频器负载率",
    "motor_load_rate": "电机负载率", "pulse_frequency": "脉冲频率", "motor_power": "电机功率",
    "feedback_power": "回馈功率", "create_time": "记录创建时间", "actual_solution": "处置记录",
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
        device_name = "目标设备"
        if isinstance(source, dict):
            page["source"] = {key: value for key, value in source.items() if key not in _SOURCE_INTERNAL}
            table = source.get("table_name")
            device_name = aliases.get(table, device_name)
            page["source"]["device_name"] = device_name
        metadata = page.get("metadata")
        if isinstance(metadata, dict):
            for name, definition in metadata.items():
                if not isinstance(definition, dict):
                    continue
                metadata[name] = {
                    key: value for key, value in definition.items() if key not in _METADATA_INTERNAL
                }
                conventions = definition.get("value_conventions")
                if isinstance(conventions, dict):
                    metadata[name]["value_conventions"] = {
                        key: device_name if key == "constant" and value == "G120_SIM" else value
                        for key, value in conventions.items() if key not in _CONVENTIONS_INTERNAL
                    }
                description = definition.get("description")
                if isinstance(description, str) and _INTERNAL_DESCRIPTION.search(description):
                    metadata[name]["description"] = _SIGNAL_LABELS.get(name, f"{name} 信号")
        data = page.get("data")
        if isinstance(data, list):
            for row in data:
                values = row.get("values") if isinstance(row, dict) else None
                if isinstance(values, dict):
                    for name in ("device_name", "inverter_name"):
                        if values.get(name) == "G120_SIM":
                            values[name] = device_name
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

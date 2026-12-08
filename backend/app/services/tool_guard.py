import json

from tuagent.diagnosis.record import DiagnosisRecord
from tuagent.telemetry.contracts import EventArgs, MetadataArgs, QueryArgs, SummaryArgs
from tuagent.telemetry.health import HealthSummaryArgs
from tuagent.tools import ToolOutput

TELEMETRY_TOOLS = (
    ("get_signal_metadata", MetadataArgs),
    ("query_telemetry", QueryArgs),
    ("summarize_telemetry", SummaryArgs),
    ("find_code_events", EventArgs),
    ("summarize_device_health", HealthSummaryArgs),
)


def forbidden_device(allowed_sources):
    message = (
        "当前账号无权访问所请求的设备。"
        if allowed_sources
        else "尚未分配负责设备，请联系管理员。"
    )
    payload = {"status": "forbidden_device", "message": message}
    return ToolOutput(
        json.dumps(payload, ensure_ascii=False),
        details=payload,
        is_error=True,
        error_code="FORBIDDEN_DEVICE",
    )


def configure_tool_guard(registry, allowed_sources, *, diagnosis_record):
    def wrap(handler):
        async def checked(args, context):
            if args.table_name not in allowed_sources:
                return forbidden_device(allowed_sources)
            return await handler(args, context)

        return checked

    for name, model in TELEMETRY_TOOLS:
        registry.wrap_handler(name, model, wrap)
    if diagnosis_record:
        registry.wrap_handler("submit_diagnosis_record", DiagnosisRecord, wrap)

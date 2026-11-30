"""Run a diagnosis and render or save its supporting evidence."""

from .record import (
    DiagnosisRecord,
    EventClaim,
    ManualCauseClaim,
    TelemetryClaim,
    register_diagnosis_record_tool,
    render_diagnosis_markdown,
    verify_diagnosis_record,
)
from .report import (
    CHECKS,
    FaultScan,
    count_report,
    event_facts,
    event_scan,
    resolved_window,
)
from .report import save_diagnosis, stop_report, text_sha256, tool_receipts
from .runner import (
    FAULT_DIAGNOSIS,
    build_diagnosis_agent,
    EventQuestion,
    diagnosis_agent,
    event_question,
    load_builtin_diagnosis_skills,
    run_diagnosis,
)
from .voltage import voltage_read

__all__ = [
    "CHECKS",
    "DiagnosisRecord",
    "EventClaim",
    "ManualCauseClaim",
    "TelemetryClaim",
    "build_diagnosis_agent",
    "register_diagnosis_record_tool",
    "render_diagnosis_markdown",
    "verify_diagnosis_record",
    "FAULT_DIAGNOSIS",
    "EventQuestion",
    "FaultScan",
    "count_report",
    "diagnosis_agent",
    "event_facts",
    "event_question",
    "event_scan",
    "load_builtin_diagnosis_skills",
    "resolved_window",
    "run_diagnosis",
    "save_diagnosis",
    "stop_report",
    "text_sha256",
    "tool_receipts",
    "voltage_read",
]

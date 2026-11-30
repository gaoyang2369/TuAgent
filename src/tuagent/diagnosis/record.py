"""Structured diagnosis claims checked against model-visible business tool receipts."""

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints

from ..telemetry.contracts import CodeField
from ..tools import ToolContext, ToolOutput, ToolRegistry
from .types import Payload, Receipt

Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


class _RecordModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EventClaim(_RecordModel):
    event_ref: Text = Field(description="原样引用本会话工具返回的事件 ref。")
    code: Text
    code_field: CodeField
    trigger_beijing: Text | None = None
    new_trigger_count: int | None = Field(
        default=None,
        ge=0,
        description="Total confirmed new triggers in the cited scan.",
    )
    note: str


class TelemetryClaim(_RecordModel):
    ref: Text = Field(description="原样引用本会话工具返回的采样点或统计桶 ref。")
    field: Text
    value: FiniteFloat | str
    unit: str
    time_beijing: Text
    note: str
    metric: (
        Literal[
            "min",
            "max",
            "mean",
            "latest",
            "rate_per_second",
            "total_ms",
            "longest_continuous_ms",
        ]
        | None
    ) = Field(
        default=None,
        description=(
            "query_telemetry 原始点必须省略 metric 或填 null。仅对 summarize_telemetry "
            "结果填写 min、max、mean、rate_per_second、total_ms 或 longest_continuous_ms，"
            "对 summarize_device_health 结果填写 min、max 或 latest，均须与引用值对应。"
        ),
    )


class ManualCauseClaim(_RecordModel):
    code: Text
    document_number: Text
    edition: Text
    pdf_page: int = Field(ge=1)
    applicability_status: Literal[
        "candidate_only", "matches_supplied_scope", "document_scope_only"
    ]
    quote: Text = Field(description=(
        "必须是本次 search_manual 返回的 kind='cause' 段落 excerpt 中的逐字子串。"
        "不要填写 diagnostic_value（如 r0949）、remedy 或 cross_reference 摘录。"
    ))
    assessment: Text


class DiagnosisRecord(_RecordModel):
    subject_type: Literal[
        "fault", "alarm", "anomaly", "normal", "insufficient_evidence"
    ]
    title: Text
    summary: Text
    table_name: Text
    profile_version: Text
    requested_range_beijing: Text
    coverage_summary: Text
    events: list[EventClaim] = Field(default_factory=list)
    telemetry_claims: list[TelemetryClaim] = Field(default_factory=list)
    manual_causes: list[ManualCauseClaim] = Field(default_factory=list)
    pending_checks: list[Text] = Field(default_factory=list)
    limitations: list[Text] = Field(default_factory=list)


@dataclass
class _Evidence:
    events: dict[str, list[Payload]] = field(default_factory=lambda: defaultdict(list))
    signals: dict[str, list[Payload]] = field(default_factory=lambda: defaultdict(list))
    entries: list[Payload] = field(default_factory=list)
    causes: list[Payload] = field(default_factory=list)

    def scan(self, page: Payload) -> None:
        for event in [*page.get("events", []), page.get("latest_confirmed_trigger")]:
            if event:
                self.events[event["ref"]].append(
                    {
                        "code": event["code"],
                        "code_field": page["code_field"],
                        "trigger_beijing": (event.get("trigger") or {}).get(
                            "time_beijing"
                        ),
                        "new_trigger_count": page["new_trigger_count"],
                    }
                )

    def signal(
        self,
        ref: str,
        name: str,
        metric: str | None,
        value: Any,
        unit: str,
        times: tuple[str, ...],
    ) -> None:
        if value is not None:
            self.signals[ref].append(
                {
                    "field": name,
                    "metric": metric,
                    "value": value,
                    "unit": unit,
                    "time_beijing": times,
                }
            )

    def buckets(self, page: Payload) -> None:
        for bucket in page.get("buckets", []):
            start, end = bucket["start_beijing"], bucket["end_beijing"]
            times = (start, f"[{start}, {end})")
            for name, stats in bucket["signals"].items():
                unit = stats["unit"]
                for metric in ("min", "max", "mean", "rate_per_second"):
                    value = stats.get(metric)
                    measured: tuple[str, ...] = times
                    if isinstance(value, dict):
                        measured = (*times, value["time_beijing"])
                        value = value["value"]
                    self.signal(
                        bucket["ref"],
                        name,
                        metric,
                        value,
                        f"{unit}/s" if metric == "rate_per_second" else unit,
                        measured,
                    )
                for metric in ("total_ms", "longest_continuous_ms"):
                    value = stats.get("threshold_duration", {}).get(metric)
                    self.signal(bucket["ref"], name, metric, value, "ms", times)

    def collect(self, tool: str, page: Payload) -> None:
        if tool == "find_code_events":
            self.scan(page)
        elif tool == "query_telemetry":
            for point in page.get("data", []):
                for name, value in point["values"].items():
                    if point["valid"].get(name):
                        self.signal(
                            point["ref"],
                            name,
                            None,
                            value,
                            page["metadata"][name]["stored_unit"] or "",
                            (point["time_beijing"],),
                        )
        elif tool == "summarize_telemetry":
            self.buckets(page)
        elif tool == "summarize_device_health":
            for key in ("fault_summary", "alarm_summary"):
                if key in page:
                    self.scan(page[key])
            for name, stats in page.get("signal_stats", {}).items():
                for metric in ("min", "max", "latest"):
                    point = stats.get(metric)
                    if point:
                        self.signal(
                            point["ref"],
                            name,
                            metric,
                            point["value"],
                            stats["unit"],
                            (point["time_beijing"],),
                        )


def _matches(key: str, claimed: Any, observed: Any) -> bool:
    if (
        key == "value"
        and isinstance(claimed, (int, float))
        and isinstance(observed, (int, float))
    ):
        return abs(claimed - observed) <= 1e-6
    if key == "time_beijing" and isinstance(observed, tuple):
        return claimed in observed
    return claimed == observed


def _check_fields(label: str, candidates: list[Payload], fields: Payload) -> list[str]:
    if not candidates:
        return [f"{label}: ref 未出现在本数据源的有效证据中"]
    for key, claimed in fields.items():
        if claimed is None:
            continue
        candidates = [row for row in candidates if _matches(key, claimed, row[key])]
        if not candidates:
            return [f"{label}: {key}={claimed!r} 与回执不一致"]
    return []


def _check_manual(claim: ManualCauseClaim, evidence: _Evidence) -> list[str]:
    label = f"{claim.code} {claim.document_number} {claim.edition} p.{claim.pdf_page}"

    def matches(item: Payload) -> bool:
        ref = item["reference"]
        return (
            item["code"],
            ref["document_number"],
            ref["edition"],
            item["applicability"]["status"],
        ) == (
            claim.code,
            claim.document_number,
            claim.edition,
            claim.applicability_status,
        )

    documents = {
        entry["reference"].get("sha256") for entry in evidence.entries if matches(entry)
    }
    if not documents:
        return [f"{label}: 缺少同码、同文档及适用状态的 lookup_drive_code 条目"]
    passages = [
        hit
        for hit in evidence.causes
        if matches(hit) and hit["reference"].get("sha256") in documents
    ]
    on_page = [
        hit for hit in passages if hit["reference"]["pdf_page"] == claim.pdf_page
    ]
    if not on_page:
        return [f"{label}: pdf_page 或文档、适用状态与 cause 段落不一致"]
    if not any(claim.quote in hit["excerpt"] for hit in on_page):
        other_pages = sorted(
            {
                hit["reference"]["pdf_page"]
                for hit in passages
                if claim.quote in hit["excerpt"]
            }
        )
        if other_pages:
            return [
                f"{label}: pdf_page 与 quote 不一致，回执中该原文出现在 {other_pages} 页"
            ]
        return [f"{label}: quote 未出现在同页 cause 摘录中"]
    return []


def verify_diagnosis_record(
    record: DiagnosisRecord, receipts: Sequence[Receipt]
) -> list[str]:
    evidence = _Evidence()
    for receipt in receipts:
        page = receipt["result"]
        if (
            receipt["is_error"]
            or not isinstance(page, dict)
            or page.get("status") != "ok"
        ):
            continue
        tool = receipt["tool"]
        if tool == "lookup_drive_code" and page.get("reference"):
            evidence.entries.append(page)
        elif tool == "search_manual":
            evidence.causes.extend(
                hit for hit in page.get("hits", []) if hit["kind"] == "cause"
            )
        else:
            source = page.get("source", {})
            if (source.get("table_name"), source.get("profile_version")) == (
                record.table_name,
                record.profile_version,
            ):
                evidence.collect(tool, page)
    errors = []
    for event in record.events:
        errors.extend(
            _check_fields(
                event.event_ref,
                evidence.events.get(event.event_ref, []),
                event.model_dump(exclude={"event_ref", "note"}),
            )
        )
    for signal in record.telemetry_claims:
        errors.extend(
            _check_fields(
                signal.ref,
                evidence.signals.get(signal.ref, []),
                signal.model_dump(exclude={"ref", "note"}),
            )
        )
    for cause in record.manual_causes:
        errors.extend(_check_manual(cause, evidence))
    return errors


def render_diagnosis_markdown(record: DiagnosisRecord) -> str:
    subject = {
        "fault": "故障",
        "alarm": "报警",
        "anomaly": "信号异常",
        "normal": "正常运行",
        "insufficient_evidence": "证据不足",
    }[record.subject_type]
    lines = [
        f"# {record.title}",
        "",
        "## 摘要",
        "",
        f"诊断类型：{subject}。",
        "",
        record.summary,
        "",
        "## 数据范围",
        "",
        f"- 数据源 `{record.table_name}`，字段版本 `{record.profile_version}`。",
        f"- 请求窗口（北京时间）{record.requested_range_beijing}",
        f"- 覆盖情况：{record.coverage_summary}",
        "",
        "## 观测事实与时间线",
        "",
    ]
    for event in record.events:
        count = (
            f"，窗内确认新触发 {event.new_trigger_count} 次"
            if event.new_trigger_count is not None
            else ""
        )
        lines.append(
            f"- {event.code_field} `{event.code}`，{event.trigger_beijing or '触发时刻未知'}{count}。"
            f"{event.note}（`{event.event_ref}`）"
        )
    for claim in record.telemetry_claims:
        metric = f" {claim.metric}" if claim.metric else ""
        lines.append(
            f"- {claim.time_beijing}，{claim.field}{metric} {claim.value} {claim.unit}。"
            f"{claim.note}（`{claim.ref}`）"
        )
    if not record.events and not record.telemetry_claims:
        lines.append("无已引用的事件或遥测观测。")
    lines.extend(["", "## 吻合的候选原因与手册依据", ""])
    for cause in record.manual_causes:
        lines.append(
            f"- {cause.code}：{cause.assessment} 「{cause.quote}」"
            f"（{cause.document_number}，{cause.edition}，PDF 第 {cause.pdf_page} 页，{cause.applicability_status}）"
        )
    if not record.manual_causes:
        lines.append("无已引用的手册原因。")
    lines.extend(["", "## 待核实项与结论边界", ""])
    lines.extend(f"- 待核实：{item}" for item in record.pending_checks)
    lines.extend(f"- 边界：{item}" for item in record.limitations)
    if not record.pending_checks and not record.limitations:
        lines.append("记录中未列出额外待核实项或限制。")
    return "\n".join(lines) + "\n"


def register_diagnosis_record_tool(
    registry: ToolRegistry, receipt_provider: Callable[[], Sequence[Receipt]]
) -> None:
    async def submit(args: DiagnosisRecord, context: ToolContext) -> ToolOutput:
        errors = verify_diagnosis_record(args, receipt_provider())
        if errors:
            payload: Payload = {"status": "evidence_mismatch", "errors": errors}
        else:
            payload = {
                "status": "accepted",
                "record": args.model_dump(mode="json"),
                "markdown": render_diagnosis_markdown(args),
            }
        return ToolOutput(
            json.dumps(payload, ensure_ascii=False),
            details=payload,
            is_error=bool(errors),
        )

    registry.register(
        "submit_diagnosis_record",
        "Check cited evidence from this session and render the "
        "accepted diagnosis as Markdown. Correct mismatches using the returned errors.",
        DiagnosisRecord,
        submit,
        read_only=False,
    )

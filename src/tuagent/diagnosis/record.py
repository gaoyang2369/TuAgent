"""Structured diagnosis claims checked against model-visible business tool receipts."""

import json
import re
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StringConstraints

from ..telemetry.contracts import CodeField
from ..telemetry.data import BEIJING, EPOCH
from ..tools import ToolContext, ToolOutput, ToolRegistry
from .types import Payload, Receipt

Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
DEFAULT_DEVICE_ALIASES = {
    "sim_normal": "1# 变频电机",
    "sim_f07900_blocked": "2# 变频电机",
    "sim_f30002_overvoltage": "3# 变频电机",
    "sim_f07011_overtemp": "4# 变频电机",
}
_APPLICABILITY_LABELS = {
    "candidate_only": "参考手册",
    "matches_supplied_scope": "设备配置匹配",
    "document_scope_only": "系列参考手册",
}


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
            "对 summarize_device_health 结果填写 min、max、mean 或 latest；mean 使用信号的 ref "
            "与请求窗口起始时间或区间，均须与引用值对应。"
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
                bounds = page.get("requested_range", {})
                start, end = bounds.get("start_beijing"), bounds.get("end_beijing")
                if start and end:
                    refs = [stats.get("ref") or page.get("ref")]
                    if not refs[0]:
                        # Older saved health receipts exposed only point refs.
                        refs = [
                            point["ref"] for metric in ("min", "max", "latest")
                            if (point := stats.get(metric))
                        ]
                    for ref in set(refs):
                        if ref:
                            self.signal(ref, name, "mean", stats.get("mean"), stats["unit"],
                                        (start, f"[{start}, {end})"))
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


def _time_key(value: Any) -> int | tuple[int, int] | None:
    if not isinstance(value, str):
        return None
    if value.startswith("[") and value.endswith(")"):
        parts = value[1:-1].split(",")
        if len(parts) == 2:
            start, end = (_time_key(part.strip()) for part in parts)
            if isinstance(start, int) and isinstance(end, int):
                return start, end
        return None
    if not re.match(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}", value):
        return None
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=BEIJING)
        delta = parsed - EPOCH
        return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
    except (ValueError, OverflowError):
        return None


def _matches(key: str, claimed: Any, observed: Any, *, metric: str | None = None) -> bool:
    if (
        key == "value"
        and isinstance(claimed, (int, float))
        and isinstance(observed, (int, float))
    ):
        tolerance = max(1e-2, abs(observed) * 1e-3) if metric in (
            "mean", "rate_per_second"
        ) else 1e-4
        return abs(claimed - observed) <= tolerance
    if key in ("time_beijing", "trigger_beijing"):
        if isinstance(observed, tuple):
            return any(_matches(key, claimed, time) for time in observed)
        if claimed == observed:
            return True
        normalized = _time_key(claimed)
        return normalized is not None and normalized == _time_key(observed)
    return claimed == observed


def _check_fields(label: str, candidates: list[Payload], fields: Payload) -> list[str]:
    if not candidates:
        return [f"{label}: ref 未出现在本数据源的有效证据中"]
    for key, claimed in fields.items():
        if claimed is None:
            continue
        candidates = [
            row for row in candidates
            if _matches(key, claimed, row[key], metric=row.get("metric"))
        ]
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


def render_diagnosis_markdown(
    record: DiagnosisRecord, device_aliases: Mapping[str, str] | None = None
) -> str:
    aliases = {**DEFAULT_DEVICE_ALIASES, **(device_aliases or {})}
    device = aliases.get(record.table_name, "目标设备")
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
        f"- 设备：{device}。",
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
            f"{event.note}"
        )
    for claim in record.telemetry_claims:
        metric = f" {claim.metric}" if claim.metric else ""
        value, unit = claim.value, claim.unit
        if unit == "ms" and isinstance(value, (int, float)):
            seconds = value / 1000
            divisor, unit = (3600, "h") if abs(seconds) >= 3600 else (
                (60, "min") if abs(seconds) >= 60 else (1, "s")
            )
            value = f"{seconds / divisor:.6g}"
            metric = {" total_ms": " 累计时长", " longest_continuous_ms": " 最长连续时长"}.get(
                metric, metric
            )
        lines.append(
            f"- {claim.time_beijing}，{claim.field}{metric} {value} {unit}。"
            f"{claim.note}"
        )
    if not record.events and not record.telemetry_claims:
        lines.append("无已引用的事件或遥测观测。")
    lines.extend(["", "## 吻合的候选原因与手册依据", ""])
    for cause in record.manual_causes:
        lines.append(
            f"- {cause.code}：{cause.assessment} 「{cause.quote}」"
            f"（{cause.document_number}，{cause.edition}，PDF 第 {cause.pdf_page} 页，"
            f"{_APPLICABILITY_LABELS[cause.applicability_status]}）"
        )
    if not record.manual_causes:
        lines.append("无已引用的手册原因。")
    lines.extend(["", "## 待核实项与结论边界", ""])
    lines.extend(f"- 待核实：{item}" for item in record.pending_checks)
    lines.extend(f"- 边界：{item}" for item in record.limitations)
    if not record.pending_checks and not record.limitations:
        lines.append("记录中未列出额外待核实项或限制。")
    markdown = "\n".join(lines) + "\n"
    for name, display in aliases.items():
        markdown = markdown.replace(name, display)
    markdown = markdown.replace("g120_sim_v1", "字段定义")
    for status, display in _APPLICABILITY_LABELS.items():
        markdown = markdown.replace(status, display)
    return re.sub(r"(?<![A-Za-z0-9_])sim_[A-Za-z0-9_]+(?![A-Za-z0-9_])", "目标设备", markdown)


def register_diagnosis_record_tool(
    registry: ToolRegistry, receipt_provider: Callable[[], Sequence[Receipt]],
    *, device_aliases: Mapping[str, str] | None = None,
) -> None:
    async def submit(args: DiagnosisRecord, context: ToolContext) -> ToolOutput:
        errors = verify_diagnosis_record(args, receipt_provider())
        if errors:
            payload: Payload = {"status": "evidence_mismatch", "errors": errors}
        else:
            payload = {
                "status": "accepted",
                "record": args.model_dump(mode="json"),
                "markdown": render_diagnosis_markdown(args, device_aliases),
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

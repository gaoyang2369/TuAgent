from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator
from tuagent.telemetry.contracts import RETENTION_MS, EpochMs, Seconds, TableName

WindowMode = Literal["last_seconds", "range", "none"]
ManualScope = Literal["all", "global", "private"]
Title = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
ModelName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
]
Subject = Literal["fault", "alarm", "anomaly", "normal", "insufficient_evidence"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Window(Input):
    mode: WindowMode
    last_seconds: Seconds | None = None
    start_ms: EpochMs | None = None
    end_ms: EpochMs | None = None

    @model_validator(mode="after")
    def consistent(self):
        if self.mode == "last_seconds":
            if (
                self.last_seconds is None
                or self.start_ms is not None
                or self.end_ms is not None
            ):
                raise ValueError("相对时间窗只能指定 last_seconds")
        elif self.mode == "range":
            if (
                self.last_seconds is not None
                or self.start_ms is None
                or self.end_ms is None
                or not 0 < self.end_ms - self.start_ms <= RETENTION_MS
            ):
                raise ValueError("固定时间窗须有起止时间，跨度不超过七天")
        elif any(
            value is not None
            for value in (self.last_seconds, self.start_ms, self.end_ms)
        ):
            raise ValueError("无时间窗时不能指定时间参数")
        return self


class SessionChanges(Input):
    title: Title | None = None
    default_source: TableName | None = None
    default_window_mode: WindowMode | None = None
    default_last_seconds: Seconds | None = None
    default_start_ms: EpochMs | None = None
    default_end_ms: EpochMs | None = None
    manual_scope: ManualScope | None = None
    model_name: ModelName | None = None

    @model_validator(mode="after")
    def required_values(self):
        for key in self.model_fields_set & {
            "title",
            "default_window_mode",
            "manual_scope",
        }:
            if getattr(self, key) is None:
                raise ValueError(f"{key} cannot be null")
        return self


class RunInput(Input):
    prompt: Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
    override_source: TableName | None = None
    override_window: Window | None = None
    manual_scope: ManualScope | None = None


class Resource(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class SessionInfo(Resource):
    id: str
    title: str
    default_source: str | None
    default_window_mode: WindowMode
    default_last_seconds: int | None
    default_start_ms: int | None
    default_end_ms: int | None
    manual_scope: ManualScope
    model_name: str | None
    message_count: int
    total_tokens: int
    last_message_at: datetime | None
    created_at: datetime
    updated_at: datetime


class HistoryItem(Resource):
    id: int
    seq_no: int
    run_id: str | None
    role: str
    content: str
    tool_calls_json: list | None
    tool_call_id: str | None
    tool_name: str | None
    is_error: bool
    error_code: str | None
    details_json: Any
    created_at: datetime


class DiagnosisSummary(Resource):
    id: str
    session_id: str
    run_id: str
    subject_type: Subject
    title: str
    summary: str
    table_name: str
    profile_version: str
    primary_code: str | None
    requested_range_beijing: str
    coverage_summary: str
    created_at: datetime


class DiagnosisDetail(DiagnosisSummary):
    record_json: dict
    markdown_report: str | None


class SessionDetail(SessionInfo):
    messages: list[HistoryItem]
    diagnosis_records: list[DiagnosisSummary]


class HistoryPage(SessionInfo):
    messages: list[HistoryItem]
    older_cursor: str | None
    latest_cursor: str | None
    replaced: bool


class TraceSummary(Resource):
    run_id: str
    session_id: str
    model_name: str
    status: str
    error_code: str | None
    turns_count: int
    tool_calls_count: int
    duration_ms: float
    input_tokens: int
    output_tokens: int
    total_tokens: int
    estimated_cost_usd: Decimal
    started_at: datetime
    finished_at: datetime | None


class TraceDetail(TraceSummary):
    request_id: str | None
    trace_id: str | None
    spans_json: dict | list | None


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class TracePage(Page[TraceSummary]):
    usage: dict[str, int]

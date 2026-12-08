import json
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from tuagent.manual.contracts import ManualEdition

Scope = Literal["global", "private"]


class ResolvedManualInfo(BaseModel):
    id: str
    source: Literal["manual", "baseline"]
    matched_by: Literal["metadata", "sha256", "baseline"]
    file_path: str
    document_number: str
    edition: str
    canonical_document_number: str
    canonical_edition: str
    language: str
    file_name: str
    scope: Scope
    status: str


class ResolvedManualList(BaseModel):
    items: list[ResolvedManualInfo]


class DetectedManualMetadata(BaseModel):
    document_number: str = ""
    edition: str = ""
    language: str = ""
    device_series: str = ""
    control_units: list[str] = Field(default_factory=list)
    firmware_versions: list[str] = Field(default_factory=list)


class ManualInspectResponse(BaseModel):
    sha256: str
    page_count: int | None
    matches_baseline: bool
    duplicate_scopes: list[Scope] = Field(default_factory=list)
    detected: DetectedManualMetadata


class UploadEdition(ManualEdition):
    language: str = Field(default="en", min_length=1, max_length=32, pattern=r"\S")
    page_start: int | None = Field(default=None, ge=1, le=4294967295)
    page_end: int | None = Field(default=None, ge=1, le=4294967295)

    @field_validator("control_units", "firmware_versions", mode="before")
    @classmethod
    def parse_list(cls, value):
        if isinstance(value, str):
            return (
                json.loads(value)
                if value.lstrip().startswith("[")
                else value.split(",")
            )
        return value

    @model_validator(mode="after")
    def page_range(self) -> Self:
        if (self.page_start is None) != (self.page_end is None) or (
            self.page_start is not None and self.page_end < self.page_start
        ):
            raise ValueError("页码需成对提供，且结束页不能小于起始页")
        return self


class JobInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    manual_id: str
    job_type: str
    status: str
    progress_pct: int
    log_summary: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ManualInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)
    id: str
    owner_id: str
    scope: Scope
    file_name: str
    file_size_bytes: int
    sha256: str
    document_number: str
    edition: str
    device_series: str
    language: str
    control_units: list[str] = Field(validation_alias="control_units_json")
    firmware_versions: list[str] = Field(validation_alias="firmware_versions_json")
    page_start: int | None
    page_end: int | None
    status: str
    indexed_entries_count: int
    has_vectors: bool
    error_message: str | None
    created_at: datetime
    latest_job: JobInfo | None = None

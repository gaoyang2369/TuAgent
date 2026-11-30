"""Reassemble the model-visible pages of one voltage read, including equal-time rows."""

import json
from collections.abc import Iterator
from dataclasses import dataclass, field

from ..telemetry.contracts import PERIOD_MS, WindowArgs
from ..telemetry.data import beijing
from .types import Payload, Receipt, SampleKey


def signal_pages(
    receipts: list[Receipt], scope: WindowArgs, field_name: str
) -> Iterator[tuple[Receipt, Payload]]:
    for receipt in receipts:
        if receipt["tool"] != "query_telemetry" or receipt["is_error"]:
            continue
        page = receipt["result"]
        source = page.get("source", {})
        if (
            source.get("table_name") == scope.table_name
            and source.get("profile_version") == scope.profile_version
            and field_name in page.get("metadata", {})
            and "data" in page
        ):
            yield receipt, page


def sample_key(point: Payload) -> SampleKey:
    return point["timestamp_ms"], point["id"]


@dataclass
class VoltageRead:
    start: int
    end: int
    points: dict[SampleKey, Payload] = field(default_factory=dict)
    coverage: Payload = field(default_factory=dict)
    next_args: Payload | None = None
    last_page: bool = False

    @property
    def valid(self) -> list[Payload]:
        return [p for p in self.points.values() if p["valid"]["dc_voltage"]]

    @property
    def complete(self) -> bool:
        c = self.coverage
        return (
            self.last_page
            and len(self.points) == c["points"] == c["valid_points"]["dc_voltage"]
            and len(self.valid) == len(self.points)
            and not c["gap_count"]
            and not c["unavailable_ranges"]
            and len({ms for ms, _ in self.points}) == c["unique_timestamps"]
            and set(range(self.start, self.end, PERIOD_MS)).issubset(
                ms for ms, _ in self.points
            )
        )


def voltage_read(
    receipts: list[Receipt], scope: WindowArgs, start: int, end: int
) -> VoltageRead:
    read = VoltageRead(start, end)
    observed = {}
    revision = None
    for receipt, page in signal_pages(receipts, scope, "dc_voltage"):
        if page["metadata"]["dc_voltage"]["stored_unit"] != "V":
            raise ValueError("母线电压采样单位缺少 V 定义")
        rows = {}
        for point in page["data"]:
            ms, row_id = key = sample_key(point)
            if not start <= ms < end:
                continue
            ref = f"{scope.table_name}/{scope.profile_version}/point/{ms}/{row_id}"
            if (point["ref"], point["time_beijing"]) != (ref, beijing(ms)):
                raise ValueError("电压采样引用或北京时间与行 ID、毫秒时刻不一致")
            rows[key] = point
        observed.update(rows)
        bounds = page["requested_range"]
        if (page["coverage_scope"], bounds["start_ms"], bounds["end_ms"]) != (
            "full_window",
            start,
            end,
        ):
            continue
        args = json.loads(receipt["arguments"])
        version = (
            page["source"]["source_sha256"],
            page["window_max_id"],
            page["coverage"]["points"],
        )
        if not args.get("cursor"):
            read = VoltageRead(start, end, coverage=page["coverage"])
            revision = version
        elif (
            not read.next_args
            or args["cursor"] != read.next_args["cursor"]
            or version != revision
        ):
            continue
        read.points.update(rows)
        pagination = page["page"]
        cursor = pagination["next_cursor"]
        read.next_args = {**args, "cursor": cursor} if cursor else None
        read.last_page = not (pagination["truncated"] or cursor)
    if not read.coverage:
        read.points = observed
    return read

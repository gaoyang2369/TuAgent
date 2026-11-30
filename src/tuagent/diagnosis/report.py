"""Model-visible receipts, event selection and human-readable diagnostic evidence."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..messages import AssistantMessage, Message, ToolResultMessage
from ..telemetry.contracts import CodeField, WindowArgs
from ..telemetry.data import beijing
from .types import Payload, Receipt, SampleKey
from .voltage import VoltageRead, sample_key, signal_pages, voltage_read


def tool_receipts(messages: tuple[Message, ...]) -> list[Receipt]:
    receipts: list[Receipt] = []
    pending = {}
    turn = 0
    for message in messages:
        if isinstance(message, AssistantMessage):
            turn += 1
            pending = {call.id: call for call in message.tool_calls}
        elif isinstance(message, ToolResultMessage):
            call = pending.pop(message.tool_call_id)
            try:
                payload = json.loads(message.content)
            except ValueError:
                payload = message.content
            receipts.append(
                {
                    "turn": turn,
                    "id": call.id,
                    "tool": call.name,
                    "arguments": call.arguments,
                    "is_error": message.is_error,
                    "result": payload,
                }
            )
        else:
            pending.clear()
    return receipts


@dataclass
class FaultScan:
    start: int
    end: int
    pages: list[Payload]
    latest: Payload | None


def resolved_window(receipts: list[Receipt], window: WindowArgs) -> WindowArgs | None:
    if window.start_ms is not None:
        return window
    for r in receipts:
        if r["tool"] == "find_code_events" and not r["is_error"]:
            args = json.loads(r["arguments"])
            page = r["result"]
            if (
                args.get("last_seconds") == window.last_seconds
                and page.get("source", {}).get("table_name") == window.table_name
                and page["source"].get("profile_version") == window.profile_version
            ):
                bounds = page["requested_range"]
                return WindowArgs(
                    table_name=window.table_name,
                    profile_version=window.profile_version,
                    start_ms=bounds["start_ms"],
                    end_ms=bounds["end_ms"],
                )
    return None


def event_scan(
    receipts: list[Receipt],
    window: WindowArgs,
    *,
    code_field: CodeField = "fault_code",
    target_code: str | None = None,
) -> FaultScan | None:
    """Require scans covering the request; never infer the last event from a prefix."""
    fixed = resolved_window(receipts, window)
    if fixed is None:
        return None
    start, end = fixed.start_ms, fixed.end_ms
    assert start is not None and end is not None
    spans = []
    for r in receipts:
        if r["tool"] != "find_code_events" or r["is_error"]:
            continue
        args = json.loads(r["arguments"])
        page = r["result"]
        if (
            args.get("table_name") != window.table_name
            or page.get("target_code") != target_code
            or page.get("code_field") != code_field
            or page.get("source", {}).get("table_name") != window.table_name
            or page.get("source", {}).get("profile_version") != window.profile_version
            or page.get("status") not in ("ok", "no_coverage")
        ):
            continue
        bounds = page["requested_range"]
        lo, hi = bounds["start_ms"], bounds["end_ms"]
        if "latest_confirmed_trigger" in page:
            latest = page["latest_confirmed_trigger"]
        elif not (page.get("events_truncated") or page.get("content_truncated")):
            # Archived receipts predate the summary.
            latest = next(
                (ev for ev in reversed(page["events"]) if ev["trigger"]), None
            )
        else:
            continue
        if latest is not None:
            if target_code and latest["code"] != target_code:
                continue
            ms, row_id = sample_key(latest["trigger"])
            ref = f"{window.table_name}/{window.profile_version}/{code_field}/{latest['code']}/{ms}/{row_id}"
            if (
                not lo <= ms < hi
                or latest["ref"] != ref
                or latest["trigger"]["time_beijing"] != beijing(ms)
            ):
                continue
        spans.append((lo, hi, latest, page))

    # An exact partition makes both the last trigger and the sum of counts meaningful.
    paths: dict[int, tuple[int, Payload | None, Payload]] = {}
    for lo, hi, event, page in sorted(spans, key=lambda item: item[:2], reverse=True):
        if start <= lo < hi and (hi == end or hi in paths) and lo not in paths:
            paths[lo] = (hi, event, page)
    if start not in paths:
        return None
    latest = None
    pages = []
    cursor = start
    while cursor < end:
        cursor, event, page = paths[cursor]
        pages.append(page)
        if event is not None:
            latest = event
    return FaultScan(start, end, pages, latest)


def coverage_line(page: Payload) -> str:
    bounds = page["requested_range"]
    coverage = page.get("coverage", {})
    return (
        f"`{page['source']['table_name']}/{page['source']['profile_version']}` "
        f"北京时间 [{bounds['start_beijing']}, {bounds['end_beijing']})，"
        f"覆盖 {coverage.get('status', '未知')}，实有 {coverage.get('points', '未知')} 点，"
        f"预期 {coverage.get('expected_points', '未知')} 点。"
    )


def count_report(scan: FaultScan) -> str:
    page = scan.pages[0]
    label = (
        (page["target_code"] + " ")
        if page.get("target_code")
        else ("故障" if page["code_field"] == "fault_code" else "报警")
    )
    count = sum(p["new_trigger_count"] for p in scan.pages)
    coverage = "\n".join(coverage_line(p) for p in scan.pages)
    return f"{label}在请求窗内可确认的新触发为 {count} 次。\n\n{coverage}"


def event_facts(scan: FaultScan) -> list[str]:
    lines = [count_report(scan)]
    if scan.latest:
        event = scan.latest
        t = event["trigger"]
        label = "报警" if scan.pages[0]["code_field"] == "alarm_code" else ""
        lines.append(
            f"最近一次{label} {event['code']} 触发于北京时间 {beijing(t['timestamp_ms'])}，"
            f"行 ID {t['id']}。事件引用 `{event['ref']}`。"
        )
    for page in scan.pages:
        events = page.get("events", [])
        if page.get("event_count", 0) > len(events):
            lines.append(
                f"该事件列表可见 {len(events)} 条，全窗扫描记录了 {page['event_count']} 个带码片段。"
            )
        if scan.latest is None:
            for event in events:
                boundary = (
                    "从窗前延续的锁存"
                    if event["crosses_window_start"]
                    else event["start_boundary"]
                )
                lines.append(
                    f"{event['code']} 首边界为{boundary}，事件引用 `{event['ref']}`。"
                )
    return lines


def voltage_facts(read: VoltageRead, trigger: Payload, *, peak: bool) -> list[str]:
    c = read.coverage
    coverage = (
        f"工具覆盖 {c['status']}，共 {c['points']} 行、{c['unique_timestamps']} 个时刻"
        if c
        else "缺少对应全窗的覆盖记录"
    )
    lines = [
        f"电压取样范围为北京时间 [{beijing(read.start)}, {beijing(read.end)})。"
        f"{coverage}，实际读到 {len(read.points)} 行，其中 {len(read.valid)} 行电压有效。"
    ]
    trigger_point = read.points.get(sample_key(trigger))
    maximum = max(
        sorted(read.valid, key=sample_key),
        key=lambda p: p["values"]["dc_voltage"],
        default=None,
    )

    def observation(label: str, point: Payload) -> str:
        return (
            f"{label} | {point['values']['dc_voltage']} V | 北京时间 {point['time_beijing']} | "
            f"行 ID {point['id']} | `{point['ref']}`"
        )

    if trigger_point and trigger_point["valid"]["dc_voltage"]:
        label = "触发点母线电压"
        if peak and read.complete and trigger_point == maximum:
            label += "（全窗采样峰值首次出现）"
        lines.append(observation(label, trigger_point))
    else:
        lines.append("缺少与触发行 ID 对应的有效母线电压。")
    if peak and read.complete and maximum and maximum != trigger_point:
        lines.append(observation("全窗采样峰值首次出现", maximum))
    if peak and not read.complete:
        lines.append("电压证据未覆盖全部有效采样，全窗峰值待核实。")
        if maximum and maximum != trigger_point:
            lines.append(observation("已读有效行的最高观测值", maximum))
    return lines


# The model selects a supported cause and checks. Only evidence-backed observations
# and these qualitative interpretations can enter the delivered Markdown.
CHECKS = (
    "控制单元与固件版本",
    "进线电压",
    "减速参数与制动电阻",
    "现场保护整定值",
    "机械卡滞与编码器反馈",
    "负载与通风",
    "温度传感器",
)


def interpretation(generated: str) -> tuple[str, list[str]]:
    try:
        choice = json.loads(
            generated.strip().removeprefix("```json").removesuffix("```")
        )
    except ValueError:
        choice = None
    if isinstance(choice, dict):
        cause = choice.get("cause")
        checks = choice.get("checks")
        return (
            cause.strip() if isinstance(cause, str) else "",
            [c for c in CHECKS if isinstance(checks, list) and c in checks],
        )
    # Old model reports were free text. Recover only identifiable choices.
    selected = re.search(r"“\*\*([^*\n]+)\*\*”", generated)
    cause = selected.group(1).strip() if selected else ""
    if cause and not cause.endswith(".") and cause + "." in generated:
        cause += "."
    return cause, [c for c in CHECKS if c in generated]


@dataclass(frozen=True)
class ManualEvidence:
    heading: Payload
    reference: Payload
    quote: str
    status: str
    selected: bool


def manual_evidence(
    receipts: list[Receipt], code: str, preferred: str
) -> ManualEvidence | None:
    headings = {}
    hits: list[Payload] = []
    for r in receipts:
        if r["is_error"]:
            continue
        page = r["result"]
        if (
            r["tool"] == "lookup_drive_code"
            and page.get("code") == code
            and page.get("reference")
        ):
            headings[page["reference"]["sha256"]] = page
        if r["tool"] == "search_manual":
            hits.extend(
                h
                for h in page.get("hits", [])
                if h["code"] == code and h["kind"] == "cause"
            )
    fallback = None
    for h in hits:
        ref = h["reference"]
        heading = headings.get(ref["sha256"])
        status = h["applicability"]["status"]
        if not heading or status not in (
            "candidate_only",
            "matches_supplied_scope",
            "document_scope_only",
        ):
            continue
        excerpt = h["excerpt"]
        if preferred and preferred in excerpt:
            return ManualEvidence(heading, ref, preferred, status, True)
        if fallback is None:
            fallback = ManualEvidence(heading, ref, excerpt, status, False)
    return fallback


def thermal_history(
    receipts: list[Receipt], scope: WindowArgs, t: int
) -> tuple[str, SampleKey | None]:
    signals = ("motor_load_rate", "motor_temp", "current_actual")
    buckets: dict[str, tuple[int, int, dict[str, str]]] = {}
    alarm = None
    for receipt in receipts:
        if receipt["is_error"] or receipt["tool"] not in (
            "find_code_events",
            "summarize_telemetry",
        ):
            continue
        page = receipt["result"]
        source = page.get("source", {})
        if (source.get("table_name"), source.get("profile_version")) != (
            scope.table_name,
            scope.profile_version,
        ):
            continue
        if page.get("code_field") == "alarm_code":
            for e in [*page.get("events", []), page.get("latest_confirmed_trigger")]:
                if e and e["trigger"] and e["code"] == "A07910":
                    ms = e["trigger"]["timestamp_ms"]
                    if t - 10800000 <= ms <= t and (
                        alarm is None or ms > alarm["trigger"]["timestamp_ms"]
                    ):
                        alarm = e
        if page.get("calculation", {}).get("bucket_seconds") == 1800:
            for b in page["buckets"]:
                if t - 10800000 <= b["start_ms"] < b["end_ms"] <= t + 1800000:
                    _, _, means = buckets.setdefault(
                        b["ref"], (b["start_ms"], b["end_ms"], {})
                    )
                    for name, stats in b["signals"].items():
                        if name in signals and stats.get("mean") is not None:
                            means[name] = f"{name} {stats['mean']:.2f} {stats['unit']}"
    lines = [
        f"- [{beijing(start)}, {beijing(end)}) 均值："
        + "，".join(means[name] for name in signals if name in means)
        for start, end, means in sorted(buckets.values(), key=lambda b: b[:2])
        if means
    ]
    if alarm:
        lines.append(
            f"观察到前序报警 `{alarm['ref']}`，北京时间 {alarm['trigger']['time_beijing']}。"
        )
    return "\n".join(lines), sample_key(alarm["trigger"]) if alarm else None


def mechanical_facts(
    receipts: list[Receipt],
    scope: WindowArgs,
    event: Payload,
    alarm_key: SampleKey | None = None,
) -> tuple[str, bool]:
    """Keep samples that establish operating conditions around the confirmed trigger."""
    t = event["trigger"]["timestamp_ms"]
    signals = {
        "F30002": ("speed_setpoint", "speed_actual", "torque_actual", "actual_power"),
        "F07900": ("speed_setpoint", "speed_actual", "torque_actual", "current_actual"),
        "F07011": ("motor_load_rate", "motor_temp", "current_actual"),
    }.get(event["code"], ())
    rows: dict[SampleKey, dict[str, str]] = {}
    negative_power = False
    for name in signals:
        for _, page in signal_pages(receipts, scope, name):
            for p in page["data"]:
                ms, row_id = key = sample_key(p)
                if not p["valid"][name] or (
                    key != alarm_key and not t - 30000 <= ms <= t
                ):
                    continue
                value = p["values"][name]
                if name == "actual_power" and ms < t and value < 0:
                    negative_power = True
                if key == alarm_key or (
                    ms >= t - 15000 and (ms != t or row_id == event["trigger"]["id"])
                ):
                    rows.setdefault(key, {})[name] = (
                        f"{value} {page['metadata'][name]['stored_unit'] or ''}".strip()
                    )
    lines = []
    for (ms, row_id), values in sorted(rows.items()):
        lines.append(
            f"- {beijing(ms)}，行 ID {row_id}，"
            + "，".join(f"{k} {v}" for k, v in values.items())
        )
    return "\n".join(lines), negative_power


def stop_report(
    receipts: list[Receipt],
    scope: WindowArgs,
    scan: FaultScan,
    generated: str,
    *,
    voltage_only: bool = False,
) -> str:
    """Render the entire delivered report from the same receipts used for acceptance."""
    lines = event_facts(scan)
    event = scan.latest
    if not event:
        return "\n\n".join(lines)
    t = event["trigger"]["timestamp_ms"]
    if voltage_only or event["code"] == "F30002":
        pad = 0 if voltage_only else 30000
        read = voltage_read(receipts, scope, t - pad, t + pad + 1)
        lines.extend(voltage_facts(read, event["trigger"], peak=not voltage_only))
    if not voltage_only:
        alarm_key = None
        if event["code"] == "F07011":
            trend, alarm_key = thermal_history(receipts, scope, t)
            lines.append(trend or "缺少触发前的半小时趋势或前序报警证据。")
        samples, negative = mechanical_facts(receipts, scope, event, alarm_key)
        if samples:
            lines.append(samples)
        preferred, checks = interpretation(generated)
        manual = manual_evidence(receipts, event["code"], preferred)
        if manual:
            heading, ref, quote = manual.heading, manual.reference, manual.quote
            lines.append(
                f"## 手册与候选原因\n\n{ref['document_number']}，{ref['edition']}。"
                f"条目“{heading['meaning']}”见 PDF 第 {heading['reference']['pdf_page']} 页。"
                f"原因引文见 PDF 第 {ref['pdf_page']} 页：“{quote}”（{manual.status}）。"
            )
            if (
                manual.selected
                and negative
                and re.search(
                    r"\b(?:regenerat\w*|energy fed back)\b|回馈能量|能量回馈",
                    quote,
                    re.I,
                )
            ):
                lines.append(
                    "触发前测到负轴功率，符合电机在减速中向母线回馈能量的候选解释。"
                )
            elif manual.selected:
                lines.append("模型选取了上述手册原因作为候选，仍需现场核实。")
        else:
            lines.append("缺少能与该报码条目配对的手册原因引文。")
        if checks:
            lines.append("## 待核实项\n\n" + "、".join(checks) + "。")
    label = "报警" if scan.pages[0]["code_field"] == "alarm_code" else "停机"
    title = "最近触发点的母线电压" if voltage_only else f"最近一次{label}诊断"
    return f"# {title}\n\n" + "\n\n".join(lines)


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf8")).hexdigest()


def save_diagnosis(record: Payload, out: Path) -> tuple[Path | None, Path]:
    """Publish a new pair, or a separate failure receipt. Publish the Markdown last."""
    if out.suffix.lower() != ".md":
        raise ValueError("Expected a .md output path")
    out.parent.mkdir(parents=True, exist_ok=True)
    if record["status"] != "completed" or not record.get("markdown"):
        path = out.with_name(f"{out.stem}.failed-{uuid4().hex}.json")
        with path.open("x", encoding="utf8") as f:
            json.dump(record, f, ensure_ascii=False, indent=2)
        return None, path
    target = out
    while True:
        if not target.exists():
            path = target.with_suffix(".json")
            try:
                reservation = path.open("x", encoding="utf8")
                break
            except FileExistsError:
                pass
        target = out.with_name(f"{out.stem}-{uuid4().hex}.md")
    temporary = None
    try:
        with reservation:
            json.dump(record, reservation, ensure_ascii=False, indent=2)
        with NamedTemporaryFile(
            "w", dir=out.parent, delete=False, encoding="utf8", newline="\n"
        ) as f:
            temporary = Path(f.name)
            f.write(record["markdown"])
        temporary.replace(target)
    except BaseException:
        path.unlink(missing_ok=True)
        if temporary:
            temporary.unlink(missing_ok=True)
        raise
    return target, path

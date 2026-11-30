"""Fault diagnosis through the six read-only business tools."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .agent import Agent
from .diagnosis_report import (
    FaultScan,
    count_report,
    CHECKS,
    event_facts,
    event_scan,
    stop_report,
    resolved_window,
    text_sha256,
    tool_receipts,
)
from .diagnosis_voltage import voltage_read
from .messages import AssistantMessage, ToolCall
from .manual import register_manual_tools
from .model import ModelProvider
from .telemetry import TELEMETRY_ANALYSIS_PROMPT, register_telemetry_tools
from .telemetry.contracts import WindowArgs
from .telemetry.data import beijing
from .tools import ToolExecutor, ToolRegistry

FAULT_DIAGNOSIS = """fault-diagnosis · G120_SIM
根据用户实际所问选工具。手册原因、最短时间等知识问题直接 search_manual；
当天实际故障次数用 find_code_events，按问题限定代码。收费需要服务报价，库存需要库存系统。
问题仅问“手册列了哪些原因”时，只在手册中取证，用户已描述的现象就是检索问题，
即使提到“今天”也不查询任何现场数据，不从表名猜报码。摘录被截断时，只列原文可见项，不推断总数。只问“报了几次”时，
仅用 find_code_events 取 new_trigger_count，成功后直接答次数、期间与覆盖。
以下流程只在用户要求解释一次实际跳闸、停机时执行。先用 find_code_events 读取指定窗口。原问指定报码时每次按该码读取，没有指定时读取全部 fault_code。
以全窗 latest_confirmed_trigger 为最近可确认触发，即使 events 列表被截断。只问“跳闸了几次”时直接使用 new_trigger_count 与覆盖。
相对时间用该次返回的 requested_range 固定起止；分窗时连续覆盖这个范围。
若请求窗内没有 trigger，直接结束诊断并报告本窗计数、延续状态与覆盖。此时不得扩大窗口、
不得改用 last_seconds 或窗口外的故障回答。只有本窗已确认触发时才读取其前后背景。
异常细查只用所选源。围绕观测到的 T 可向前后读取背景，窗口外事件不计为本窗触发。
- F30002 读 T±30秒（右端加1毫秒以包含末点），同点对齐指令/实速、转矩、actual_power、
  feedback_power、dc_voltage、fault_code。按 next_cursor 读齐 T±30 秒内所有行（同毫秒可有多个 ID），核对 coverage 后才报峰值和首次峰值行。
  摘出减速前、负轴功率、峰值和跳闸后的实测点。两种功率同源，只计一项证据。
- F07900 读 T 前60秒至后30秒，同点对齐指令、实速、转矩、电流和报码；
  区分机械卡滞假设与已观测的零速高转矩。
- F07011 先看 T 前3小时至后30分钟的电流、负载率、温度趋势（长窗截断时先用半小时
  分桶覆盖全程，再对关键窗口看分钟桶）；在该段定位 alarm_code=A07910，
  从两个事件返回的 trigger.timestamp_ms 分别读取触发点前后各3秒的原始电流、负载率、温度与两种代码；每次仅取这五个字段，报告各自的行ID与温度。缺前史就标明可证边界。
以实际代码 lookup_drive_code，并用同码 search_manual 查“原因”，设备系列传 G120_SIM。
手册是 candidate_only，控制单元和固件未知；标题与原因分别引用返回的版次、PDF 页和英文原句。
表名只用于选源。现场保护阈值需现场配置；不要把观测值称为设定值。
对具体停机诊断，只使用工具可见的有效采样和手册原文形成一份中文 Markdown 诊断记录。按“观测事实”
“吻合的候选原因”“待核实项”组织。注明源、字段版本、查询时刻、请求和实际覆盖、缺口。
数值带单位、北京时间和行ID或桶起止、字段、指标；逐字引用手册原因。简洁列出关键点。没有逐点细查的事件只报告计数。参数编号以 p 开头，页码取 pdf_page。
时间以工具的 time_beijing 字段为准，避免手算。"""


def diagnosis_agent(
    provider: ModelProvider,
    window: WindowArgs,
    index_dir: Path,
    *,
    env_file: Path | None = None,
    manual_pilot: bool = False,
    event_target_code: str | None = None,
) -> Agent:
    window.require_window()
    registry = ToolRegistry()
    register_telemetry_tools(
        registry, env_file=env_file, event_target_code=event_target_code
    )
    register_manual_tools(registry, index_dir=index_dir, chinese_pilot=manual_pilot)
    scope = f"本次数据源 {window.table_name}。"
    if event_target_code:
        scope += f"原问已限定 target_code={event_target_code}，首次读取、分窗和复核均沿用此码。"
    if window.start_ms is not None:
        scope += (
            f"请求窗口 [{window.start_ms}, {window.end_ms}) 毫秒，"
            f"北京时间 [{beijing(window.start_ms)}, {beijing(window.end_ms)})。"
        )
    else:
        scope += f"请求窗口为最近 {window.last_seconds} 秒。"
    return Agent(
        provider,
        tools=registry,
        max_turns=18,
        system_prompt="\n\n".join((TELEMETRY_ANALYSIS_PROMPT, FAULT_DIAGNOSIS, scope)),
    )


def _review_prompt(scan: FaultScan) -> str:
    event = scan.latest
    t = event["trigger"]["timestamp_ms"]
    scope = (
        f"复核原请求 [{scan.start}, {scan.end}) 内最后一次已确认触发 "
        f"{event['ref']}，北京时间 {beijing(t)}。"
    )
    if event["code"] == "F30002":
        return (
            scope + f"用 query_telemetry 查 [{t - 30000}, {t + 30001}) 的 dc_voltage，"
            "按有效原始点核对首次峰值、单位、北京时间、行 ID。结合触发前实际转速、转矩、轴功率、"
            "同码查码和手册原因原文形成最终中文解释。已有可见证据可直接复用。"
        )
    if event["code"] == "F07011":
        return (
            scope + f"用 summarize_telemetry 查 [{t - 10800000}, {t + 1800000})，"
            "半小时桶只取 motor_load_rate 和 motor_temp 的 mean；再读触发附近的分钟桶，"
            "对齐 A07910 与故障采样，附手册原句及页码。"
        )
    return scope + "按故障指引核对该次事件附近采样及同码手册原句，再给出中文诊断。"


@dataclass(frozen=True)
class EventQuestion:
    target: str | None
    field: str
    count_only: bool
    voltage_only: bool


def event_question(question: str) -> EventQuestion | None:
    codes = set(
        re.findall(
            r"(?<![A-Z0-9_])[FA][0-9]{5}(?![A-Z0-9_])",
            question.upper(),
        )
    )
    if len(codes) > 1:
        return None
    target = next(iter(codes), None)
    count = re.search(r"(几|多少)[次回]|次数|计数", question)
    trip = re.search(r"停机|跳闸|触发", question)
    latest = re.search(
        r"最近一次|最后一次|上次|这次|最近.*(?:停机|跳闸|触发)", question
    )
    explanation = re.search(r"怎么回事|原因|解释|为什么|为何|诊断|分析", question)
    voltage = re.search(r"母线电压|dc_voltage", question, re.I)
    # Positively identify a count with only scope, time and event terms. An
    # unrecognised extra request must not silently disappear behind a count.
    count_terms = (
        r"(?:\s|[，,。？！?!:：.~/–—-]|[0-9年月日时分秒点至到从]|[FA][0-9]{5}|"
        r"请问|请|帮我|查一下|查|统计|给出|算一下|这段时间|这个窗口|请求窗|窗口|内|期间|"
        r"最近|过去|今天|今日|昨天|小时|分钟|天|这台设备|设备|一共|总共|总|共|有|发生|"
        r"确认|新|触发|报告|报|停机|跳闸|故障|报警|过压|超温|堵转|了|过|的|是|为|多少|吗|呢)*"
    )
    count_only = bool(
        count
        and re.fullmatch(
            count_terms, question[: count.start()] + question[count.end() :], re.I
        )
    )
    if not (
        count_only
        and (target or re.search(r"停机|跳闸|触发|故障|报警|报了", question))
        or trip
        and (latest or explanation and "手册" not in question)
    ):
        return None
    alarm = target.startswith("A") if target else ("报警" in question and not trip)
    if count_only and not target and not alarm:
        for symptom, code in (
            ("过压", "F30002"),
            ("超温", "F07011"),
            ("堵转", "F07900"),
        ):
            if symptom in question:
                target = code
                break
    at_trigger = (
        voltage and not explanation and not re.search(r"峰值|最高|趋势|变化", question)
    )
    return EventQuestion(
        target, "alarm_code" if alarm else "fault_code", count_only, bool(at_trigger)
    )


async def _finish_voltage(agent, receipts, scope, event, voltage_only):
    t = event["trigger"]["timestamp_ms"]
    pad = 0 if voltage_only else 30000
    start, end = t - pad, t + pad + 1
    initial = dict(
        table_name=scope.table_name,
        profile_version=scope.profile_version,
        start_ms=start,
        end_ms=end,
        fields=["dc_voltage"],
        mode="window",
    )
    read = voltage_read(receipts, scope, start, end)
    if read.coverage and not read.next_args:
        return
    executor = ToolExecutor(agent.tools)
    args = read.next_args or initial
    seen = set()
    restarted = False
    while args.get("cursor") not in seen:
        seen.add(args.get("cursor"))
        call = ToolCall(
            f"voltage-page-{len(receipts) + 1}", "query_telemetry", json.dumps(args)
        )
        result = await executor.execute(call)
        (receipt,) = tool_receipts((AssistantMessage(tool_calls=(call,)), result))
        receipts.append({**receipt, "turn": None, "origin": "delivery_review"})
        payload = receipt["result"]
        if result.is_error:
            if (
                not restarted
                and isinstance(payload, dict)
                and payload.get("status") == "stale_cursor"
            ):
                restarted = True
                seen.clear()
                args = initial
                continue
            return
        cursor = payload.get("page", {}).get("next_cursor")
        if not cursor:
            return
        args = {**args, "cursor": cursor}


async def run_diagnosis(
    provider: ModelProvider,
    window: WindowArgs,
    index_dir: Path,
    question: str,
    *,
    model_name: str | None = None,
    env_file: Path | None = None,
    manual_pilot: bool = False,
) -> dict:
    """Run the six-tool agent, review the located stop, and return the deliverable and its evidence."""
    intent = event_question(question)
    agent = diagnosis_agent(
        provider,
        window,
        index_dir,
        env_file=env_file,
        manual_pilot=manual_pilot,
        event_target_code=intent.target if intent else None,
    )
    result = await agent.run(question)
    receipts = tool_receipts(result.messages)
    review = None
    scan = None
    if intent and result.status == "completed":
        selection = dict(code_field=intent.field, target_code=intent.target)
        scan = event_scan(receipts, window, **selection)
        if scan is None:
            fixed = resolved_window(receipts, window)
            bounds = (
                f"[{fixed.start_ms}, {fixed.end_ms})"
                if fixed
                else f"last_seconds={window.last_seconds}"
            )
            restriction = (
                f"target_code={intent.target}" if intent.target else "读取全部报码"
            )
            result = await agent.run(
                f"原问“{question}”。请用 find_code_events 读取窗口 {bounds} 与"
                f"数据源 {window.table_name}，code_field={intent.field}，{restriction}。"
            )
            receipts = tool_receipts(agent.history)
            scan = event_scan(receipts, window, **selection)
        if (
            result.status == "completed"
            and scan
            and scan.latest
            and not intent.count_only
        ):
            if intent.voltage_only:
                t = scan.latest["trigger"]["timestamp_ms"]
                instruction = (
                    f"核对 {scan.latest['ref']}，查 [{t}, {t + 1}) 的 dc_voltage，"
                    "按触发行 ID 对齐，答次数及该行电压。"
                )
            else:
                instruction = (
                    _review_prompt(scan) + " 工具取证完成后只返回 JSON 对象。"
                    "cause 填你判断最吻合的一句同码手册原因英文原文，无依据填空字符串。"
                    f"checks 填待核实项数组，从以下名称中选择：{'、'.join(CHECKS)}。"
                    "观测事实由工具记录生成。"
                )
            review = f"原问“{question}”。{instruction}"
            result = await agent.run(review)
            receipts = tool_receipts(agent.history)

    generated = result.text or ""
    markdown = generated
    source = "model"
    if intent and result.status == "completed":
        if scan is None:
            markdown = f"缺少覆盖请求窗的{intent.target or intent.field}事件结果，无法确定次数或最近触发。"
            source = "event receipts"
        elif intent.count_only:
            markdown = count_report(scan)
            source = "event receipts"
        else:
            try:
                if scan.latest and (
                    intent.voltage_only or scan.latest["code"] == "F30002"
                ):
                    await _finish_voltage(
                        agent, receipts, window, scan.latest, intent.voltage_only
                    )
                markdown = stop_report(
                    receipts, window, scan, generated, voltage_only=intent.voltage_only
                )
                source = "tool receipts and evidence-checked model selections"
            except ValueError as exc:
                markdown = "\n\n".join([*event_facts(scan), f"采样复核待确认。{exc}。"])
                source = "incomplete tool evidence"
    markdown = markdown.replace("\r\n", "\n").rstrip() + "\n" if markdown else ""
    fixed = resolved_window(receipts, window)
    return {
        "model": model_name,
        "question": question,
        "window": window.model_dump(),
        "status": result.status,
        "error_code": result.error_code,
        "receipts": receipts,
        "resolved_range": [fixed.start_ms, fixed.end_ms] if fixed else None,
        "review_prompt": review,
        "report": generated,
        "markdown": markdown,
        "provenance": {
            "report_source": "model",
            "report_sha256": text_sha256(generated),
            "markdown_source": source,
            "markdown_sha256": text_sha256(markdown),
        },
    }

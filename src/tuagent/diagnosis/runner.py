"""Fault diagnosis through the six read-only business tools."""

import json
import re
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from ..agent import Agent
from ..context import TokenBudgetCompactor
from ..manual import register_manual_tools
from ..messages import AssistantMessage, Message, ToolCall
from ..model import ModelProvider
from ..skills import SkillRegistry, register_skill_tools
from ..telemetry import (
    TelemetrySource,
    register_health_summary_tool,
    register_telemetry_tools,
)
from ..telemetry.contracts import CodeField, EventArgs, TableName, WindowArgs
from ..telemetry.data import beijing
from ..tools import ToolContext, ToolOutput, ToolRegistry
from ..tools.registry import ToolHandler
from .report import (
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
from .types import Payload, Receipt
from .record import DEFAULT_DEVICE_ALIASES, register_diagnosis_record_tool
from .plan import register_plan_tool
from .voltage import voltage_read

OUTPUT_DISCIPLINE = """通用输出纪律：
以专业、直接、有判断力的 SINAMICS G120 工业运维工程师口吻回答，不输出防御性免责套话。
数值、事件、故障码、手册引文与图表数据点必须来自工具回执，禁止编造；工程判断依据实际波动、
异常时序和手册机理，结论强度与证据相称。时长统一换算为 h / min / s，正文禁用原始毫秒大数。
任何包含工具调用的轮次禁止输出过程旁白、校验重试自语，直接调用工具；仅最终轮次交付正式回答。
仅查询故障或报警触发次数、事件明细时，直接调用 find_code_events，无需并发调用 7 天全信号 summarize_device_health。
工具错误根据回执修正，不得伪造成功。用户可见的规划、正文、表格和图表统一使用设备显示名，
内部标识只用于工具参数与结构化证据，不据此推测故障。
用户明确设备和时间窗优先；未指定时间且无显式默认窗时，日常查询/故障排查默认最近 1 小时
（last_seconds=3600），运行报告默认最近 24 小时（last_seconds=86400），回答注明统计时段。
按注入的当前北京时间理解日期，无需额外查时间；相对窗口以首次回执 requested_range 固定起止。
没有默认设备且用户未明确设备时，主动简短询问目标设备或是否巡检全部，不得盲扫设备。
系列名不能定位具体设备；纯手册知识问题无需询问设备或读取遥测。手册检索 device_series 传 SINAMICS G120。
"""


def _scope_event_handler(
    target: str, handler: ToolHandler[EventArgs]
) -> ToolHandler[EventArgs]:
    primary = "alarm_code" if target.startswith("A") else "fault_code"

    async def events(args: EventArgs, context: ToolContext) -> ToolOutput:
        # An explicit secondary field can investigate e.g. a warning before a fault.
        if args.code_field == primary or "code_field" not in args.model_fields_set:
            if args.target_code and args.target_code.upper() != target:
                error = {
                    "status": "target_code_conflict",
                    "code_field": primary,
                    "target_code": target,
                    "requested_code": args.target_code,
                    "message": f"请求限定 {primary}={target}",
                }
                return ToolOutput(
                    json.dumps(error, ensure_ascii=False), details=error, is_error=True
                )
            args = args.model_copy(
                update={"code_field": primary, "target_code": target}
            )
        return await handler(args, context)

    return events


def load_builtin_diagnosis_skills(allowed_names: Collection[str] | None = None) -> SkillRegistry:
    skills = SkillRegistry()
    skills.load_dir(Path(__file__).with_name("skills"), allowed_names=allowed_names)
    return skills


# Preserve the public SDK prompt constant while maintaining its text in one place.
FAULT_DIAGNOSIS = load_builtin_diagnosis_skills().get("fault-diagnosis").body


def _window_scope(window: WindowArgs) -> str:
    if window.start_ms is not None:
        assert window.end_ms is not None
        return (
            f"请求窗口 [{window.start_ms}, {window.end_ms}) 毫秒，"
            f"北京时间 [{beijing(window.start_ms)}, {beijing(window.end_ms)})。"
        )
    return f"请求窗口为最近 {window.last_seconds} 秒。"


def build_diagnosis_agent(
    provider: ModelProvider,
    index_dir: Path,
    *,
    window: WindowArgs | None = None,
    default_source: TableName | None = None,
    source: TelemetrySource | None = None,
    env_file: Path | None = None,
    expected_source_sha256: str | None = None,
    clock_ms: Callable[[], int] | None = None,
    manual_pilot: bool = False,
    history: Sequence[Message] | None = None,
    max_parallel_tools: int = 4,
    tool_timeout: float | None = 30.0,
    max_run_seconds: float | None = None,
    max_tool_calls: int | None = 36,
    max_context_tokens: int = 64_000,
    reserve_output_tokens: int = 4096,
    max_total_tokens: int | None = None,
    token_counter: Callable[[str], int] | None = None,
    max_consecutive_tool_errors: int | None = 3,
    device_aliases: Mapping[str, str] | None = None,
    extra_system_prompt: str | None = None,
    enable_plan_tool: bool = True,
    allowed_skills: Collection[str] | None = None,
    enable_diagnosis_record: bool = True,
    allowed_sources: Collection[str] | None = None,
) -> Agent:
    """Assemble a multi-turn G120 agent using its committed, uncompressed receipts."""
    skills = load_builtin_diagnosis_skills(allowed_skills)
    prompt = skills.catalog_prompt()
    prompt += "\n\n" + OUTPUT_DISCIPLINE
    if enable_plan_tool:
        prompt += "\n多步分析、诊断、报告任务先调用 update_plan 制定 3–6 步中文规划，推进时更新完整进度。"
    else:
        prompt += "\n本次未启用 update_plan，直接使用可用工具执行任务。"
    aliases = {**DEFAULT_DEVICE_ALIASES, **(device_aliases or {})}
    if allowed_sources is not None:
        aliases = {name: alias for name, alias in aliases.items() if name in allowed_sources}
    prompt += "\n内部选源映射（表名 -> 面向用户的设备显示名）：" + json.dumps(aliases, ensure_ascii=False)
    if window is not None:
        window.require_window()
        prompt += (
            f"\n\n默认数据源 {window.table_name}，字段版本 {window.profile_version}。"
            + _window_scope(window)
        )
    elif default_source is not None:
        prompt += f"\n\n默认数据源 {default_source}。"
    registry = ToolRegistry()
    for register in (register_telemetry_tools, register_health_summary_tool):
        register(
            registry,
            source=source,
            env_file=env_file,
            expected_source_sha256=expected_source_sha256,
            clock_ms=clock_ms,
        )
    register_manual_tools(registry, index_dir=index_dir, chinese_pilot=manual_pilot)
    register_skill_tools(registry, skills)
    if enable_plan_tool:
        register_plan_tool(registry)
    if extra_system_prompt:
        prompt += "\n\n" + extra_system_prompt
    # The serial submit handler sees prior results even within the current tool batch.
    if enable_diagnosis_record:
        register_diagnosis_record_tool(
            registry, lambda: tool_receipts(agent.history), device_aliases=aliases
        )
    agent = Agent(
        provider,
        system_prompt=prompt,
        tools=registry,
        max_turns=18,
        history=history,
        max_parallel_tools=max_parallel_tools,
        tool_timeout=tool_timeout,
        max_run_seconds=max_run_seconds,
        max_tool_calls=max_tool_calls,
        max_total_tokens=max_total_tokens,
        max_consecutive_tool_errors=max_consecutive_tool_errors,
        transform_context=TokenBudgetCompactor(
            max_context_tokens=max_context_tokens,
            reserve_output_tokens=reserve_output_tokens,
            token_counter=token_counter,
        ),
    )
    return agent


def diagnosis_agent(
    provider: ModelProvider,
    window: WindowArgs,
    index_dir: Path,
    *,
    env_file: Path | None = None,
    manual_pilot: bool = False,
    event_target_code: str | None = None,
    use_skills: bool = False,
    max_context_tokens: int = 64_000,
    reserve_output_tokens: int = 4096,
    max_total_tokens: int | None = None,
    token_counter: Callable[[str], int] | None = None,
) -> Agent:
    window.require_window()
    registry = ToolRegistry()
    register_telemetry_tools(registry, env_file=env_file)
    register_manual_tools(registry, index_dir=index_dir, chinese_pilot=manual_pilot)
    scope = f"本次数据源 {window.table_name}。"
    if event_target_code:
        event_target_code = event_target_code.upper()
        registry.wrap_handler(
            "find_code_events",
            EventArgs,
            partial(_scope_event_handler, event_target_code),
        )
        scope += f"原问已限定 target_code={event_target_code}，首次读取、分窗和复核均沿用此码。"
    scope += _window_scope(window)
    if use_skills:
        skills = load_builtin_diagnosis_skills()
        register_skill_tools(registry, skills)
        instructions = skills.catalog_prompt()
    else:
        skills = load_builtin_diagnosis_skills()
        instructions = "\n\n".join(
            skills.get(name).body for name in ("telemetry-analysis", "fault-diagnosis")
        )
    return Agent(
        provider,
        tools=registry,
        max_total_tokens=max_total_tokens,
        transform_context=TokenBudgetCompactor(
            max_context_tokens=max_context_tokens,
            reserve_output_tokens=reserve_output_tokens,
            token_counter=token_counter,
        ),
        max_turns=18,
        system_prompt=instructions + "\n\n" + OUTPUT_DISCIPLINE + "\n内部选源映射："
        + json.dumps(DEFAULT_DEVICE_ALIASES, ensure_ascii=False) + "\n\n" + scope,
    )


def _review_prompt(scan: FaultScan) -> str:
    event = scan.latest
    assert event is not None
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
    return scope + "核对该次事件附近采样及同码手册原句，再给出中文诊断。"


@dataclass(frozen=True)
class EventQuestion:
    target: str | None
    field: CodeField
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
    trip = re.search(r"停机|跳闸", question)
    event = trip or re.search(r"故障|触发|报警", question)
    latest = re.search(
        r"最近一次|最后一次|上次|这次|最近.*(?:停机|跳闸|触发|报警)", question
    )
    explanation = re.search(r"怎么回事|原因|解释|为什么|为何|诊断|分析", question)
    voltage = r"(?:直流)?(?:母线电压|dc_voltage)"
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
    at_trigger = False
    if re.search(voltage, question, re.I):
        window_stat = re.search(
            r"最[低高大小]|极[大小值]|峰值|平均|均值|趋势|变化|斜率|波动|"
            r"\b(?:min|max|mean|rate)\b|"
            r"[前后]\s*[0-9零一二两三四五六七八九十百半.]+\s*(?:毫秒|秒|分|小时|天|ms|s|min|h)|"
            r"(?:毫秒|秒|分钟|小时|天|\d\s*(?:ms|s|min|h))\s*(?:之)?[前后]",
            question,
            re.I,
        )
        point = (
            r"(?:触发|跳闸|停机|报警)(?:的)?(?:时刻|时间点|时(?!间)|点|瞬间|那一刻|行)"
        )
        at_trigger = bool(
            re.search(
                rf"{point}[，,\s]*(?:的)?\s*{voltage}|"
                rf"{voltage}\s*(?:在)?(?:最后一次|最近一次)?{point}",
                question,
                re.I,
            )
        )
        if window_stat or (not at_trigger and not explanation):
            # Keep the model's answer from the requested telemetry window and metric.
            return None
        at_trigger = at_trigger and not explanation
    event_count = count_only and (target or event or "报了" in question)
    review_event = (event or target) and (
        latest or event and explanation and "手册" not in question
    )
    if not (event_count or at_trigger or review_event):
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
    return EventQuestion(
        target, "alarm_code" if alarm else "fault_code", count_only, at_trigger
    )


async def _finish_voltage(
    agent: Agent,
    receipts: list[Receipt],
    scope: WindowArgs,
    event: Payload,
    voltage_only: bool,
) -> None:
    t = event["trigger"]["timestamp_ms"]
    pad = 0 if voltage_only else 30000
    start, end = t - pad, t + pad + 1
    initial: Payload = dict(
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
    executor = agent.tool_executor()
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
) -> Payload:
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
        scan = event_scan(
            receipts, window, code_field=intent.field, target_code=intent.target
        )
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
            scan = event_scan(
                receipts, window, code_field=intent.field, target_code=intent.target
            )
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

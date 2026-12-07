"""Scripted model turns. Only the public question and SDK tool views enter this script."""

import json
import re

from tests.fakes import ScriptedModel
from tuagent import AssistantMessage, ModelReply, ModelToolResult, ModelUsage, ToolCall
from tuagent.telemetry.data import beijing

# Explicit zero usage on every local model turn; exercise the same trace accounting as live.
ZERO = ModelUsage(0, 0, 0)


def call(name, args, call_id=None):
    return ToolCall(call_id or name, name, json.dumps(args, ensure_ascii=False))


def batch(*calls):
    return ModelReply(AssistantMessage(tool_calls=calls), "tool_calls", ZERO)


def answer(text):
    return ModelReply(AssistantMessage(text), usage=ZERO)


def views(request):
    return {
        m.tool_call_id: json.loads(m.content)
        for m in request.messages
        if isinstance(m, ModelToolResult)
    }


def cause_hit(receipts):
    return next(h for h in receipts["search_manual"]["hits"] if h["kind"] == "cause")


def citation(hit):
    ref = hit["reference"]
    return f"{hit['excerpt']} [{ref['document_number']} · P{ref['pdf_page']}]"


def chart(data):
    return "\n```chart\n" + json.dumps(data, ensure_ascii=False) + "\n```"


def report(request):
    h = views(request)["summarize_device_health"]
    items = [
        {
            "name": label,
            "unit": "s",
            "value": h["status_breakdown"][key]["confirmed_duration_ms"] / 1000,
        }
        for key, label in (("RUNNING", "运行"), ("STOPPED", "停止"), ("FAULT", "故障"))
    ]
    buckets = h["event_buckets"]
    trend = h["trend_buckets"]
    start = h["requested_range"]["start_beijing"]
    end = h["requested_range"]["end_beijing"]
    return answer(
        "\n".join(
            [
                "## 一、综合健康结论",
                "观测到故障触发，需排查最近一次停机。",
                "## 二、运行状态与可用率",
                "按连续采样间隔统计各状态的确认时长。",
                chart({"type": "donut", "title": "状态时长", "items": items}),
                "## 三、故障与报警态势",
                "触发集中于末段采样。",
                chart(
                    {
                        "type": "bar",
                        "title": "事件分布",
                        "xAxis": [b["label"] for b in buckets],
                        "series": [
                            {"name": label, "data": [b[key] for b in buckets]}
                            for key, label in (
                                ("fault_triggers", "故障"),
                                ("alarm_triggers", "报警"),
                            )
                        ],
                    }
                ),
                "## 四、关键运行参数评估",
                "母线电压仅在有采样的桶中可评估。",
                chart(
                    {
                        "type": "line",
                        "title": "母线电压",
                        "xAxis": trend["labels"],
                        "series": [
                            {
                                "name": "母线电压均值",
                                "unit": "V",
                                "data": trend["signals"]["dc_voltage"]["mean"],
                            }
                        ],
                    }
                ),
                "## 五、运维排查与整改建议",
                "复核触发前后的采样与停机时序。",
                "## 六、统计范围说明",
                f"北京时间 {start} 至 {end}。采集存在缺口。",
            ]
        )
    )


def archive_steps(scope, code, manual, prompt):
    field = {"F30002": "dc_voltage", "F07011": "motor_temp", "F07900": "speed_actual"}[code]
    events = [call("find_code_events", scope | {"target_code": code})]
    if "A07910" in prompt:
        events.append(
            call(
                "find_code_events",
                scope | {"code_field": "alarm_code", "target_code": "A07910"},
                "alarm",
            )
        )

    def fetch(request):
        trigger = views(request)["find_code_events"]["latest_confirmed_trigger"]["trigger"]
        return batch(
            call(
                "query_telemetry",
                {
                    "table_name": scope["table_name"],
                    "start_ms": trigger["timestamp_ms"],
                    "end_ms": trigger["timestamp_ms"] + 1,
                    "mode": "window",
                    "fields": [field],
                },
            ),
            call("lookup_drive_code", manual),
            call("search_manual", manual | {"query": "原因"}),
        )

    def submit(request):
        receipts = views(request)
        scan = receipts["find_code_events"]
        event = scan["latest_confirmed_trigger"]
        point = receipts["query_telemetry"]["data"][0]
        hit = cause_hit(receipts)
        ref = hit["reference"]
        unit = receipts["query_telemetry"]["metadata"][field]["stored_unit"]
        summary = (
            f"{code} 于 {point['time_beijing']} 触发，行 ID {point['id']}，"
            f"实测 {point['values'][field]} {unit}。{citation(hit)}"
        )
        if "alarm" in receipts:
            summary += " 前兆报警：" + receipts["alarm"]["latest_confirmed_trigger"]["code"] + "。"
        return batch(
            call(
                "submit_diagnosis_record",
                {
                    "subject_type": "fault",
                    "title": f"{code} 诊断",
                    "summary": summary,
                    "table_name": scope["table_name"],
                    "profile_version": scan["source"]["profile_version"],
                    "requested_range_beijing": f"[{beijing(scope['start_ms'])}, {beijing(scope['end_ms'])})",
                    "coverage_summary": f"共 {scan['coverage']['points']} 点。",
                    "events": [
                        {
                            "event_ref": event["ref"],
                            "code": code,
                            "code_field": "fault_code",
                            "trigger_beijing": point["time_beijing"],
                            "note": "最近一次确认触发",
                            "new_trigger_count": scan["new_trigger_count"],
                        }
                    ],
                    "telemetry_claims": [
                        {
                            "ref": point["ref"],
                            "field": field,
                            "value": point["values"][field],
                            "unit": unit,
                            "time_beijing": point["time_beijing"],
                            "note": "触发点",
                        }
                    ],
                    "manual_causes": [
                        {
                            "code": code,
                            "document_number": ref["document_number"],
                            "edition": ref["edition"],
                            "pdf_page": ref["pdf_page"],
                            "quote": hit["excerpt"],
                            "assessment": "手册原因候选",
                            "applicability_status": hit["applicability"]["status"],
                        }
                    ],
                },
            )
        )

    return [
        batch(*events),
        fetch,
        submit,
        lambda req: answer(views(req)["submit_diagnosis_record"]["record"]["summary"]),
    ]


def scripted_model(prompt, source, window):
    match = re.search(r"[FA]\d{5}", prompt)
    code = match[0] if match else None
    manual = {"device_series": "SINAMICS G120", "code": code}
    scope = {"table_name": source, **(window or {})}
    if "归档" in prompt:
        return ScriptedModel(*archive_steps(scope, code, manual, prompt))
    if "只统计" in prompt:
        args = scope | {
            "target_code": code,
            "code_field": "alarm_code" if code.startswith("A") else "fault_code",
        }
        return ScriptedModel(
            batch(call("find_code_events", args)),
            lambda req: answer(
                f"{code} 在窗口内确认触发 {views(req)['find_code_events']['new_trigger_count']} 次。"
            ),
        )
    if "仅查手册" in prompt:
        return ScriptedModel(
            batch(call("search_manual", manual | {"query": "原因"})),
            lambda req: answer(code + " 的原因：" + citation(cause_hit(views(req)))),
        )
    if "查不到" in prompt:
        return ScriptedModel(
            batch(call("lookup_drive_code", manual)),
            lambda req: (
                answer(f"手册未收录 {code}，无法确认原因。")
                if views(req)["lookup_drive_code"]["status"] == "not_found"
                else answer("查到条目。")
            ),
        )
    if not source:
        return ScriptedModel(answer("请指定要查询的设备编号。"))
    health = batch(call("summarize_device_health", scope | {"signals": ["dc_voltage"]}))
    if "六章节" in prompt:
        return ScriptedModel(health, report)

    def inspection(req):
        h = views(req)["summarize_device_health"]
        if h["status"] == "no_coverage":
            return answer("窗口内无采样，无法判断故障。")
        if not any(h[key]["new_trigger_count"] for key in ("fault_summary", "alarm_summary")):
            return answer("窗口内运行平稳，无故障与报警。")
        return answer("观测到异常事件。")

    return ScriptedModel(health, inspection)

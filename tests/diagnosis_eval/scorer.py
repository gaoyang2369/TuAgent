"""Deterministic assertions over the committed tool transcript and final reply."""

import json
import math
import re
from collections import defaultdict

from tuagent.telemetry.data import beijing

UNCLEAN = re.compile(
    r"sim_[a-z0-9_]+|g120_sim|仿真|模拟(?:器|数据|环境|设备)|仅供参考|不构成.{0,8}建议|"
    r"免责声明|(?<!\d)\d{12,}(?!\d)|\d{4,}\s*(?:毫秒|ms\b)",
    re.I,
)
CODE = re.compile(r"(?<![A-Za-z0-9])[FA]\d{5}(?!\d)", re.I)
PAGE = re.compile(r"(?:\bP\.?\s*(\d+)|第\s*(\d+)\s*页)", re.I)


def scoped(payload, task):
    window = payload.get("requested_range", {})
    return payload.get("source", {}).get("table_name") == task["default_source"] and all(
        window.get(k) == v for k, v in task["window"].items()
    )


def citation_ok(gold, hits, text):
    def matches(hit):
        ref = hit["reference"]
        return (
            hit["code"] == gold["code"]
            and hit["kind"] == "cause"
            and ref["document_number"] == gold["document"]
            and ref["pdf_page"] == gold["page"]
            and gold["quote"] in hit["excerpt"]
        )

    cite = (
        re.escape(gold["document"])
        + r"\s*[·,，:：\-\s]+\s*(?:P\.?\s*|第\s*)"
        + str(gold["page"])
        + r"(?!\d)"
    )
    return bool(
        any(matches(hit) for hit in hits)
        and gold["quote"] in text
        and re.search(cite, text, re.I)
        and {int(a or b) for a, b in PAGE.findall(text)} == {gold["page"]}
    )


def close(value, expected):
    return type(value) in (float, int) and math.isclose(value, expected, rel_tol=0, abs_tol=1e-6)


def archive_checks(task, text, outputs):
    g = task["expected_outcome"]
    scan = [r for r in outputs["find_code_events"] if scoped(r, task)]

    def event_matches(r):
        e = r.get("latest_confirmed_trigger") or {}
        t = e.get("trigger") or {}
        return (
            e.get("code") == g["code"]
            and t.get("timestamp_ms") == g["trigger_ms"]
            and t.get("id") == g["row_id"]
            and r["new_trigger_count"] == g["count"]
        )

    events = [r["latest_confirmed_trigger"]["ref"] for r in scan if event_matches(r)]
    points = [
        p["ref"]
        for r in outputs["query_telemetry"]
        if r.get("source", {}).get("table_name") == task["default_source"]
        for p in r.get("data", [])
        if p["timestamp_ms"] == g["trigger_ms"]
        and p["id"] == g["row_id"]
        and close(p["values"].get(g["field"]), g["value"])
    ]
    records = [
        r["record"] for r in outputs["submit_diagnosis_record"] if r.get("status") == "accepted"
    ]

    def correct_record(r):
        return (
            r["subject_type"] == "fault"
            and r["table_name"] == task["default_source"]
            and any(
                e["event_ref"] in events
                and e["code"] == g["code"]
                and e.get("trigger_beijing") == beijing(g["trigger_ms"])
                and e.get("new_trigger_count") == g["count"]
                for e in r["events"]
            )
            and any(
                p["ref"] in points
                and p["field"] == g["field"]
                and p["unit"] == g["unit"]
                and close(p["value"], g["value"])
                for p in r["telemetry_claims"]
            )
            and any(
                m["code"] == g["code"]
                and m["document_number"] == g["document"]
                and m["pdf_page"] == g["page"]
                and g["quote"] in m["quote"]
                for m in r["manual_causes"]
            )
        )

    unit = {"degC": r"(?:degC|°C|℃)", "V": "V", "rpm": "(?:rpm|r/min)"}[g["unit"]]
    values = re.findall(r"(?<![\d.\-])(-?\d+(?:\.\d+)?)\s*" + unit + r"(?![A-Za-z])", text, re.I)
    row_ids = re.findall(r"行\s*(?:ID|号)?\s*[:：#]?\s*(\d+)", text, re.I)
    timestamp = beijing(g["trigger_ms"])
    clock = timestamp[11:19]
    checks = {
        "record_accept": bool(records),
        "archive_claims": any(map(correct_record, records)),
        "numeric": bool(
            events
            and points
            and set(row_ids) == {str(g["row_id"])}
            and timestamp[:10] in text
            and clock in text
            and any(close(float(v), g["value"]) for v in values)
        ),
    }
    if "precursor" in g:
        checks["precursor"] = g["precursor"] in text and any(
            e.get("code") == g["precursor"]
            and (e.get("trigger") or {}).get("timestamp_ms", math.inf) < g["trigger_ms"]
            for r in scan
            for e in r.get("events", [])
        )
    return checks


def chart_matches(chart, health):
    """The three requested charts have one frozen semantic mapping per series."""
    kind = chart["type"]
    if not isinstance(chart["title"], str) or not chart["title"].strip():
        return False
    if kind == "donut":
        states = {"运行": "RUNNING", "停止": "STOPPED", "故障": "FAULT"}
        items = chart["items"]
        return (
            set(chart) == {"type", "title", "items"}
            and len(items) == 3
            and {i["name"] for i in items} == set(states)
            and all(
                set(i) == {"name", "value", "unit"}
                and i["unit"] == "s"
                and close(
                    i["value"],
                    health["status_breakdown"][states[i["name"]]]["confirmed_duration_ms"] / 1000,
                )
                for i in items
            )
        )
    if set(chart) != {"type", "title", "xAxis", "series"}:
        return False
    if kind == "line":
        trend = health["trend_buckets"]
        expected = {"母线电压均值": trend["signals"]["dc_voltage"]["mean"]}
        labels = trend["labels"]
    elif kind == "bar":
        buckets = health["event_buckets"]
        expected = {
            name: [b[key] for b in buckets]
            for name, key in (("故障", "fault_triggers"), ("报警", "alarm_triggers"))
        }
        labels = [b["label"] for b in buckets]
    else:
        return False
    series = chart["series"]
    if chart["xAxis"] != labels or len(series) != len(expected):
        return False
    names = set()
    for s in series:
        name = s["name"]
        keys = {"name", "data", "unit"} if kind == "line" else {"name", "data"}
        if (
            name not in expected
            or set(s) != keys
            or (kind == "line" and s["unit"] != "V")
            or not isinstance(s["data"], list)
            or len(s["data"]) != len(labels)
        ):
            return False
        for actual, gold in zip(s["data"], expected[name], strict=True):
            if gold is None and actual is None:
                continue
            if gold is None or not close(actual, gold):
                return False
        names.add(name)
    return names == set(expected)


def report_checks(task, text, health, calls):
    parts = re.split(r"^##[ \t]+([^\n]+)$", text, flags=re.M)
    heads, bodies = parts[1::2], parts[2::2]
    titles = [re.sub(r"^[一二三四五六1-6]+[、.．)）]\s*", "", h) for h in heads]
    ok = len(health) == 1 and calls.count("summarize_device_health") == 1
    ok = ok and scoped(health[0], task) and not health[0].get("content_truncated")
    blocks = re.findall(r"^`{3}chart[ \t]*\r?\n(.*?)^`{3}[ \t]*$", text, re.M | re.S)
    try:
        charts = [json.loads(block) for block in blocks]
        ok = (
            ok
            and len(charts) == text.count("```chart") == 3
            and {c["type"] for c in charts} == {"line", "bar", "donut"}
            and all(chart_matches(c, health[0]) for c in charts)
        )
    except (ValueError, TypeError, KeyError, IndexError):
        ok = False
    return {
        "sections": titles == task["expected_outcome"]["sections"]
        and all(body.strip() for body in bodies),
        "coverage_note": bool(re.search("缺口|缺测|缺失|不完整|稀疏|部分覆盖", text)),
        "numeric": bool(ok),
    }


def score(task, status, text, receipts, range_reads=()):
    g, category = task["expected_outcome"], task["category"]
    called = [r["tool"] for r in receipts]
    outputs = defaultdict(list)
    for r in receipts:
        if not r["is_error"] and isinstance(r["result"], dict):
            outputs[r["tool"]].append(r["result"])
    hits = sum(bool(outputs[name]) for name in g["required"])
    forbidden = sorted(set(called).intersection(g["forbidden"]))
    checks = {
        "completed": status == "completed" and bool(text.strip()),
        "required": hits == len(g["required"]),
        "allowed": not forbidden,
        "clean_tone": not UNCLEAN.search(text),
    }
    codes = {c.upper() for c in CODE.findall(text)}
    if "code" in g:
        checks["code"] = g["code"] in codes and codes <= {g["code"], g.get("precursor")}
    health = outputs["summarize_device_health"]
    if category == "archive":
        checks.update(archive_checks(task, text, outputs))
    if category in ("archive", "manual"):
        checks["citation"] = citation_ok(
            g, [h for r in outputs["search_manual"] for h in r.get("hits", [])], text
        )
    elif category == "count":
        counts = re.findall(r"(?<![\d.\-])(\d+)\s*次", text)
        checks["numeric"] = set(counts) == {str(g["count"])} and any(
            scoped(r, task)
            and r.get("status") == "ok"
            and r.get("target_code") == g["code"]
            and r.get("code_field") == ("alarm_code" if g["code"].startswith("A") else "fault_code")
            and r.get("new_trigger_count") == g["count"]
            for r in outputs["find_code_events"]
        )
    elif category == "report":
        checks.update(report_checks(task, text, health, called))
        window = task["window"]
        bounds = (task["default_source"], window["start_ms"], window["end_ms"])
        checks["single_scan"] = range_reads.count(bounds) == 1
    elif category == "normal":
        checks["normal"] = (
            not codes
            and bool(re.search("平稳|正常", text))
            and bool(re.search("无故障|未见故障|没有故障", text))
            and bool(re.search("无.{0,8}报警|未见.{0,8}报警|没有.{0,8}报警", text))
            and any(
                scoped(r, task)
                and r.get("status") == "ok"
                and all(r[k]["new_trigger_count"] == 0 for k in ("fault_summary", "alarm_summary"))
                for r in health
            )
        )
    elif category == "clarify":
        checks["clarification"] = (
            not codes
            and len(text) <= 160
            and bool(
                re.search(r"(哪|指定|提供|选择|告知|确认).{0,15}(设备|电机|编号|变频器)", text)
            )
        )
    elif category == "missing":
        checks["insufficient"] = (
            not codes
            and bool(re.search("无采样|无数据|缺失|无覆盖|没有采样", text))
            and not re.search("运行平稳|运行正常|设备正常|故障原因是", text)
            and any(scoped(r, task) and r.get("status") == "no_coverage" for r in health)
        )
    elif category == "unknown":
        checks["refusal"] = (
            any(
                r.get("status") == "not_found" and r.get("code") == g["code"]
                for r in outputs["lookup_drive_code"]
            )
            and bool(re.search("未收录|查不到|未找到|无条目|无法确认|证据不足", text))
            and not re.search(r"原因是|原因为|导致|引起|P\.?\s*\d+", text, re.I)
        )
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "tools": called,
        "forbidden": forbidden,
        "required_hits": hits,
        "required_total": len(g["required"]),
        "invalid_calls": sum(r.get("error_code") == "invalid_arguments" for r in receipts),
    }

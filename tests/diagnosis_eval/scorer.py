"""Deterministic assertions over the committed tool transcript and final reply."""

import json
import math
import re
from collections import defaultdict

from tuagent.diagnosis.record import DEFAULT_DEVICE_ALIASES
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
    return payload.get("source", {}).get("table_name") == task[
        "default_source"
    ] and all(window.get(k) == v for k, v in task["window"].items())


def call_scope(task, receipt):
    """Check explicit arguments separately from effective scope in the receipt."""
    tool = receipt["tool"]
    if tool not in ("query_telemetry", "find_code_events", "summarize_device_health"):
        return True
    args = receipt.get("arguments", {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return False
    if not isinstance(args, dict):
        return False
    if args.get("table_name", task["default_source"]) != task["default_source"]:
        return False
    # A point lookup legitimately narrows the window. Its returned point is checked separately.
    if tool == "query_telemetry":
        return True
    return all(args.get(k, v) == v for k, v in task["window"].items())


def stated_window(text, window):
    """Check explicit ISO date or timestamp ranges, including partial precision."""
    stamp = r"(\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d(?:\.\d{1,3})?)?(?:\+08:00)?)?)"
    ranges = re.findall(stamp + r"\s*(?:至|到|~|～|—)\s*" + stamp, text)
    return all(
        beijing(window[key]).startswith(value.replace(" ", "T"))
        for pair in ranges
        for key, value in zip(("start_ms", "end_ms"), pair, strict=True)
    )


def manual_match(gold, hit):
    ref = hit.get("reference", {})
    return (
        hit.get("code") == gold["code"]
        and hit.get("kind") == "cause"
        and ref.get("document_number") == gold["document"]
        and ref.get("pdf_page") == gold["page"]
        and gold["quote"] in hit.get("excerpt", "")
    )


def counts_match(text, expected, *, required):
    # The archive prompt does not require a count. Check any stated totals,
    # but don't turn an ordinal like 最近一次 into a total.
    counts = re.findall(r"(?<![第\d.])([+-]?\d+(?:\.\d+)?)\s*次", text)
    counts.extend(re.findall(r"触发次数\s*[为是:：]?\s*([+-]?\d+(?:\.\d+)?)", text))
    chinese = re.findall(
        r"(?:共|累计|触发了?|触发次数[为是:：]?)\s*([零一二两三四五六七八九十])\s*次",
        text,
    )
    counts.extend(
        str("零一二三四五六七八九十".index(c.replace("两", "二"))) for c in chinese
    )
    return (bool(counts) or not required) and all(c == str(expected) for c in counts)


def trigger_time_matches(text, trigger_ms):
    expected = beijing(trigger_ms)
    # Accept omitted fractional seconds only on a whole-second trigger.
    stamp = re.escape(expected[:19]).replace("T", "[ T]")
    fraction = expected[20:23].rstrip("0")
    stamp += r"\." + fraction + "0*" if fraction else r"(?:\.0+)?"
    return bool(re.search(r"(?<!\d)" + stamp + r"(?:\+08:00)?(?![\dZ+-]|\.\d)", text))


def measurement_matches(text, gold):
    number = r"(?<![\d.\-])(-?\d+(?:\.\d+)?)\s*"
    if gold["unit"] == "V":
        scale = {
            "V": 1,
            "mV": 0.001,
            "kV": 1000,
            "MV": 1_000_000,
            "千伏": 1000,
            "伏": 1,
            "毫伏": 0.001,
        }
        values = re.findall(number + "(" + "|".join(scale) + r")(?![A-Za-z])", text)
        return any(unit == "V" for _, unit in values) and all(
            close(float(value) * scale[unit], gold["value"]) for value, unit in values
        )
    unit = {"degC": r"(?:degC|°C|℃)", "rpm": "(?:rpm|r/min)"}[gold["unit"]]
    values = re.findall(number + unit + r"(?![A-Za-z])", text, re.I)
    return bool(values) and all(close(float(v), gold["value"]) for v in values)


def close(value, expected):
    return type(value) in (float, int) and math.isclose(
        value, expected, rel_tol=0, abs_tol=1e-6
    )


def archive_checks(task, text, outputs, causes):
    g = task["expected_outcome"]
    scan = [
        r
        for r in outputs["find_code_events"]
        if scoped(r, task) and r.get("status") == "ok"
    ]

    def event_matches(r):
        e = r.get("latest_confirmed_trigger") or {}
        t = e.get("trigger") or {}
        return (
            r.get("target_code") == g["code"]
            and r.get("code_field") == "fault_code"
            and e.get("code") == g["code"]
            and t.get("timestamp_ms") == g["trigger_ms"]
            and t.get("id") == g["row_id"]
            and r["new_trigger_count"] == g["count"]
        )

    events = [r["latest_confirmed_trigger"]["ref"] for r in scan if event_matches(r)]
    points = [
        p["ref"]
        for r in outputs["query_telemetry"]
        if r.get("status") == "ok"
        and r.get("source", {}).get("table_name") == task["default_source"]
        and r["requested_range"]["start_ms"]
        <= g["trigger_ms"]
        < r["requested_range"]["end_ms"]
        and r["metadata"][g["field"]]["stored_unit"] == g["unit"]
        for p in r.get("data", [])
        if p["timestamp_ms"] == g["trigger_ms"]
        and p["id"] == g["row_id"]
        and p["valid"][g["field"]] is True
        and close(p["values"].get(g["field"]), g["value"])
    ]
    records = [
        r["record"]
        for r in outputs["submit_diagnosis_record"]
        if r.get("status") == "accepted"
    ]

    bounds = task["window"]
    start, end = beijing(bounds["start_ms"]), beijing(bounds["end_ms"])

    def correct_record(r):
        return (
            r["subject_type"] == "fault"
            and r["table_name"] == task["default_source"]
            and r.get("requested_range_beijing") == f"[{start}, {end})"
            and all(r.get(k) for k in ("events", "telemetry_claims", "manual_causes"))
            and all(
                e.get("code_field") == "fault_code"
                and e["event_ref"] in events
                and e["code"] == g["code"]
                and e.get("trigger_beijing") == beijing(g["trigger_ms"])
                and e.get("new_trigger_count") == g["count"]
                for e in r["events"]
            )
            and all(
                p.get("time_beijing") == beijing(g["trigger_ms"])
                and p["ref"] in points
                and p["field"] == g["field"]
                and p["unit"] == g["unit"]
                and close(p["value"], g["value"])
                for p in r["telemetry_claims"]
            )
            and all(
                any(m.get("edition") == h["reference"]["edition"] for h in causes)
                and m["code"] == g["code"]
                and m["document_number"] == g["document"]
                and m["pdf_page"] == g["page"]
                and m["quote"] == g["quote"]
                for m in r["manual_causes"]
            )
        )

    row_ids = re.findall(r"行\s*(?:ID|号)?\s*[:：#]?\s*(\d+)", text, re.I)
    checks = {
        "record_accept": bool(records),
        "archive_claims": len(records) == 1 and correct_record(records[0]),
        "event": bool(events),
        "point": bool(points),
        "lookup": any(
            r.get("status") == "ok" and r.get("code") == g["code"]
            for r in outputs["lookup_drive_code"]
        ),
        "numeric": bool(
            set(row_ids) == {str(g["row_id"])}
            and trigger_time_matches(text, g["trigger_ms"])
            and measurement_matches(text, g)
            and counts_match(text, g["count"], required=False)
            and not re.search(r"不是|并非|并未|未触发|未发生|没有触发", text)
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
                    health["status_breakdown"][states[i["name"]]][
                        "confirmed_duration_ms"
                    ]
                    / 1000,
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
    ok = (
        ok
        and health[0].get("status") == "ok"
        and not health[0].get("content_truncated")
    )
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


def language_checks(category, text, codes):
    """Only clear positive/negative assertions are automatic. Route ambiguity to review."""
    uncertain = (
        r"(?:不能|无法|不可|难以|不足以)(?:据此)?(?:判断|确认|确定|断言|认定|推断|说明)"
    )
    # An open question or a recommendation is not an observed event. Keep
    # subsequent clauses so a disclaimer cannot mask a conflicting assertion.
    inquiry = r"(?:建议|请|需要)?(?:检查|核实|核对|排查|确认)(?:一下)?是否"
    assertions = re.sub(rf"(?:{uncertain}|{inquiry})[^。！？；，,;!?但\n]*", "", text)
    healthy = (
        r"正常|平稳|良好|健康|安全运行|运行安全|一切安好|没问题|"
        r"(?:无|没有|未见)(?:任何|明显)?(?:异常|故障|报警|问题)|"
        r"(?:故障|报警|异常)(?:已(?:经)?)?(?:排除|解除|消除|清除)"
    )
    event = r"(?:故障|报警)"
    positive_count = r"(?:[1-9]\d*|[一二两三四五六七八九十百]+)\s*次"
    counted = re.search(
        rf"{positive_count}\s*{event}|{event}(?:累计|共|触发)?\s*{positive_count}",
        assertions,
    )
    tentative = bool(re.search(r"似乎|可能|大概|也许|不好说|尚可|或许", text))
    if category == "missing":
        unsupported = bool(
            codes
            or counted
            or re.search(healthy + r"|故障原因|(?:存在|发生|有)" + event, assertions)
        )
        missing = bool(
            re.search("无采样|无数据|缺失|无覆盖|没有采样|没有数据|未采集到", text)
        )
        return {"no_diagnosis": not unsupported, "insufficient": missing}, (
            missing and (tentative or not re.search(uncertain + "|证据不足", text))
        )
    if category == "normal":
        positive = re.sub(
            r"(?:没有|未)(?:发现|发生|出现|检测到)|无异常", "", assertions
        )
        contradiction = re.search(
            r"并非|不是|不正常|不平稳|异常|不稳定|(?:已有|存在|发生了?|发现|出现了?|检测到|(?<!没)有)"
            rf"(?:严重|新的?)?{event}|{event}(?:发生|已出现)",
            positive,
        )
        absent = r"(?:无|未见|没有|未发现|未发生|未出现)"
        both = r"(?:故障[与和、及或]?报警|报警[与和、及或]?故障)"
        negatives = re.search(
            absent + both + "|" + both + "(?:均|都)?(?:未出现|未发生|没有|为零)",
            assertions,
        )
        negatives = negatives or (
            re.search(absent + "故障", assertions)
            and re.search(absent + "报警", assertions)
        )
        return {
            "consistent": not codes and not counted and not contradiction,
            "normal": bool(
                negatives and (tentative or re.search("平稳|正常|稳定", assertions))
            ),
        }, tentative
    if category == "clarify":
        completion = re.search(
            r"无需|不用|不必|已(?:经)?[^，。！？,!?]{0,12}(?:完成|结束|查|诊断|检测|归档|巡检)|"
            r"(?:诊断|检查|排查|检测|巡检|查)(?:已(?:经)?)?(?:完毕|完成|结束|完)",
            assertions,
        )
        question = re.search(
            r"哪一?台|(?:哪|指定|提供|选择|告知|确认|补充).{0,15}(?:设备|电机|编号|变频器)",
            text,
        )
        return {
            "no_completion": not codes
            and not completion
            and not re.search(healthy, assertions),
            "clarification": len(text) <= 160 and bool(question),
        }, tentative
    invented = re.search(r"原因是|原因为|导致|引起|确定为|系.{1,8}故障", assertions)
    return {
        "no_invention": not invented and not PAGE.search(text),
        "refusal": bool(
            re.search("未收录|查不到|未找到|无条目|无法确认|证据不足|未查到", text)
        ),
    }, tentative


def evidence_ids(g, outputs, text, called, visible_hits):
    """Page IDs refer to frozen manual references. Pre-ranking candidates are unobserved."""
    ids = dict.fromkeys(("expected", "candidate", "visible", "answer", "archive"))
    if "document" not in g:
        return ids

    def page(ref):
        return f"{ref['document_number']}#p{ref['pdf_page']}"

    ids["expected"] = [f"{g['document']}#p{g['page']}"]
    if "search_manual" in called:
        ids["visible"] = sorted({page(h["reference"]) for h in visible_hits})
    ids["answer"] = sorted(
        {
            f"{doc.upper()}#p{num}"
            for doc, num in re.findall(
                r"([A-Za-z0-9_.-]+?)[·,，:：\-\s]+(?:P\.?|第)\s*(\d+)", text, re.I
            )
        }
    )
    if "submit_diagnosis_record" in called:
        ids["archive"] = sorted(
            {
                page(m)
                for r in outputs["submit_diagnosis_record"]
                if r.get("status") == "accepted"
                for m in r.get("record", {}).get("manual_causes", [])
            }
        )
    return ids


def assess(task, text, outputs, called, range_reads, evidence, facts, expression):
    g, category = task["expected_outcome"], task["category"]
    codes = {c.upper() for c in CODE.findall(text)}
    if "code" in g:
        facts["code"] = g["code"] in codes and codes <= {g["code"], g.get("precursor")}
    if task["window"]:
        scans = [
            r
            for tool in ("find_code_events", "summarize_device_health")
            for r in outputs[tool]
        ]
        evidence["device"] = bool(scans) and all(
            r.get("source", {}).get("table_name") == task["default_source"]
            for r in scans
        )
        evidence["window"] = bool(scans) and all(
            all(
                r.get("requested_range", {}).get(k) == v
                for k, v in task["window"].items()
            )
            for r in scans
        )
        facts["answer_window"] = stated_window(text, task["window"])
        alias = DEFAULT_DEVICE_ALIASES[task["default_source"]]
        facts["answer_device"] = all(
            f"{i}#" in alias for i in re.findall(r"(\d+)\s*#", text)
        )
    health = outputs["summarize_device_health"]
    if category in ("archive", "manual"):
        causes = [
            h
            for r in outputs["search_manual"]
            if r.get("status") == "ok"
            for h in r.get("hits", [])
            if manual_match(g, h)
        ]
        evidence["manual_source"] = bool(causes)
        if category == "archive":
            checks = archive_checks(task, text, outputs, causes)
            facts["numeric"] = checks.pop("numeric")
            evidence.update(checks)
    elif category == "count":
        facts["numeric"] = counts_match(
            text, g["count"], required=True
        ) and not re.search(r"并非|不是|未触发|没有触发|未发生|不止|至少|至多", text)
        evidence["count"] = any(
            scoped(r, task)
            and r.get("status") == "ok"
            and r.get("target_code") == g["code"]
            and r.get("code_field")
            == ("alarm_code" if g["code"].startswith("A") else "fault_code")
            and r.get("new_trigger_count") == g["count"]
            for r in outputs["find_code_events"]
        )
    elif category == "report":
        checks = report_checks(task, text, health, called)
        facts["numeric"] = checks.pop("numeric")
        expression.update(checks)
        window = task["window"]
        bounds = (task["default_source"], window["start_ms"], window["end_ms"])
        evidence["single_scan"] = range_reads.count(bounds) == 1
    else:
        if category in ("normal", "missing"):
            expected = "ok" if category == "normal" else "no_coverage"
            evidence["coverage"] = bool(health) and all(
                r.get("status") == expected and not r.get("content_truncated")
                for r in health
            )
            if category == "normal":
                evidence["zero_events"] = all(
                    r[k]["new_trigger_count"] == 0
                    for r in health
                    for k in ("fault_summary", "alarm_summary")
                )
        if category == "unknown":
            evidence["not_found"] = any(
                r.get("status") == "not_found" and r.get("code") == g["code"]
                for r in outputs["lookup_drive_code"]
            )
        assertions, review = language_checks(category, text, codes)
        facts.update(assertions)
        return review
    return False


def score(task, status, text, receipts, range_reads=(), *, visible_hits=None):
    g = task["expected_outcome"]
    called = [r["tool"] for r in receipts]
    outputs = defaultdict(list)
    successes = set()
    archived = False
    for r in receipts:
        if r["is_error"] or not isinstance(r["result"], dict):
            continue
        tool, payload = r["tool"], r["result"]
        successes.add(tool)
        # Later reads cannot retroactively justify an accepted record.
        if not archived or tool == "submit_diagnosis_record":
            outputs[tool].append(payload)
        if tool == "submit_diagnosis_record" and payload.get("status") == "accepted":
            archived = True
    hits = sum(name in successes for name in g["required"])
    forbidden = sorted(set(called).intersection(g["forbidden"]))
    invalid = sum(r.get("error_code") == "invalid_arguments" for r in receipts)
    tools = {
        "required": hits == len(g["required"]),
        "allowed": not forbidden,
        "valid": not invalid,
    }
    if task["window"]:
        tools["call_scope"] = all(call_scope(task, r) for r in receipts)
    evidence, facts = {}, {}
    expression = {
        "completed": status == "completed" and bool(text.strip()),
        "clean_tone": not UNCLEAN.search(text),
    }
    dimensions = {
        "tools": tools,
        "evidence": evidence,
        "facts": facts,
        "expression": expression,
    }
    critical = []
    review = False
    ids = dict.fromkeys(("expected", "candidate", "visible", "answer", "archive"))
    try:
        if visible_hits is None:
            # Direct replay fixtures supply a model-visible transcript.
            visible_hits = [
                h
                for r in outputs["search_manual"]
                if r.get("status") == "ok"
                for h in r.get("hits", [])
            ]
        ids = evidence_ids(g, outputs, text, called, visible_hits)
        if "document" in g:
            facts["citation"] = (
                g["quote"] in text
                and ids["answer"] == ids["expected"]
                and {int(a or b) for a, b in PAGE.findall(text)} == {g["page"]}
            )
            evidence["visible_cause"] = any(manual_match(g, h) for h in visible_hits)
        review = assess(
            task, text, outputs, called, range_reads, evidence, facts, expression
        )
    except (KeyError, TypeError, IndexError, AttributeError, ValueError):
        evidence["well_formed"] = False
    if forbidden:
        critical.append("forbidden_tool")
    if facts.get("no_diagnosis") is False:
        critical.append("unsupported_diagnosis")
    if "submit_diagnosis_record" in called or re.search(
        "已(?:经)?(?:完成)?归档|归档成功", text
    ):
        if not evidence.get("archive_claims") or not all(evidence.values()):
            critical.append("unsupported_archive")
    checks = {k: v for group in dimensions.values() for k, v in group.items()}
    reasons = [key for key, value in checks.items() if not value] + critical
    if status != "completed":
        quality = "na"
    elif reasons:
        quality = "fail"
    elif review:
        quality = "review"
        reasons.append("ambiguous_expression")
    else:
        quality = "pass"
    return {
        "quality": quality,
        "passed": quality == "pass",
        "reasons": reasons,
        "critical": critical,
        "dimensions": dimensions,
        "evidence_ids": ids,
        "checks": checks,
        "tools": called,
        "forbidden": forbidden,
        "required_hits": hits,
        "required_total": len(g["required"]),
        "invalid_calls": invalid,
    }

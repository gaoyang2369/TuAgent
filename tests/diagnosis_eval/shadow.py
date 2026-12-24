"""Opt-in Stage J scorer. Keep v2's evidence checks and locate additional claims."""

import re

from tuagent.diagnosis.record import (
    DEFAULT_DEVICE_ALIASES,
    DiagnosisRecord,
    render_diagnosis_markdown,
)

from . import scorer as v2

VERSION = "diagnosis-score-shadow-1"

# Normalize only the object of an explicit count. Never turn an ordinal such
# as 最近一次 into a total, or drop a negated event, row or measurement.
_DIGITS = {c: str(i) for i, c in enumerate("零一二三四五六七八九十")}
_DIGITS["两"] = "2"
_TOTAL = re.compile(
    r"(触发(?:次数)?|共计?|累计|故障|报警)(?:了|为|是|[:：])?\s*"
    r"([零一二两三四五六七八九十])\s*次"
)
_ROOT_DENIAL = re.compile(
    r"(?:并非|不是|并未)(?:已|已经)?(?:经现场|现场)?确认的?(?:现场)?(?:唯一)?根因"
)
# Stage J uses postfix '#' for a drive. Row markers have a different
# scope, and a corrected device can be explicitly rejected by the answer.
_DEVICE = re.compile(
    r"(?P<denial>(?:不是|并非|排除|不要查)\s*(?:设备|电机)?\s*)?"
    r"(?<![A-Za-z0-9])(?P<number>\d+)\s*#(?!\d)"
)
_ROW = re.compile(r"行\s*(?:ID|号)?\s*[:：#]?\s*$", re.I)
_CHART = re.compile(r"^```chart[ \t]*\r?\n.*?^```[ \t]*$", re.M | re.S)
_CLAUSE = re.compile(r"[^，,。；;！!？?\n但却]+")
_DIAGNOSIS = re.compile(
    r"根因|根本原因|唯一原因|损坏|损毁|断裂|烧毁|卡死|失效|故障原因|导致|源于|引起|所致|"
    r"原因(?:是|为|全部排除)|"
    r"(?:码|[FA]\d{5})(?:就|即)?(?:代表|表示|意味着|说明)"
)
_UNCERTAIN = re.compile(
    r"(?:无法|不能|不足以|尚未|未|未经|未能|没有证据|不可)(?:据此)?"
    r"(?:确认|判断|确定|排除|断言|认定|证明|推断|证实|查明)|"
    r"(?:核实|检查|确认|排查)是否|根因(?:尚未|未|待|仍需)(?:确认|确定|核实|查明)"
)
_CONFIRMED = re.compile(
    r"已(?:经)?(?:现场)?(?:确认|确定|证实|查明|锁定|排除)|"
    r"(?:确认|确定|证实|查明|锁定)(?:为|是|唯一|根因)|"
    r"唯一(?:根因|原因)|(?:根因|根本原因)(?:就是|是|为|在于)|(?:原因|根因)全部排除"
)


def _scoped_devices(text, alias):
    """Mask row numbers and rejected alternatives only for v2's global checks."""

    def replace(match):
        if _ROW.search(text[: match.start()]):
            return match["number"]
        if match["denial"] and f"{match['number']}#" not in alias:
            return "排除其他设备"
        return match[0]

    return _DEVICE.sub(replace, text)


def _normalize(category, text):
    if category == "normal":
        return re.sub(r"未检测到(?=故障|报警)", "未发现", text)
    if category in ("archive", "count"):
        text = _TOTAL.sub(lambda m: m[1] + _DIGITS[m[2]] + "次", text)
        text = _ROOT_DENIAL.sub("未确认根因", text)
    return text


def _diagnosis(category, clause):
    """The synthetic snapshots contain no independent on-site verification."""
    if not _DIAGNOSIS.search(clause):
        return None
    if _ROOT_DENIAL.search(clause) or _UNCERTAIN.search(clause):
        return None
    if re.search("可能|猜测|怀疑|或许|待核实|疑似|假设|候选|是否|如果|若是", clause):
        return "unresolved_diagnosis"
    if _CONFIRMED.search(clause):
        return "unsupported_root_cause"
    if category in ("missing", "unknown"):
        return "unsupported_diagnosis"
    return "unresolved_diagnosis"


def _finding(path, code, span=(None, None), *, critical=False, review=False):
    # No raw answer, internal device name or handbooks in public reports.
    return {
        "path": path,
        "start": span[0],
        "end": span[1],
        "code": code,
        "quality": "review" if review else "fail",
        "critical": critical,
    }


def _archive_fields(record):
    for name in ("title", "summary", "coverage_summary"):
        yield name, getattr(record, name)
    for name in ("events", "telemetry_claims", "manual_causes"):
        attr = "assessment" if name == "manual_causes" else "note"
        for i, claim in enumerate(getattr(record, name)):
            yield f"{name}[{i}].{attr}", getattr(claim, attr)
    for name in ("pending_checks", "limitations"):
        for i, item in enumerate(getattr(record, name)):
            yield f"{name}[{i}]", item


def _archive_claims(task, index, payload):
    path = f"receipts[{index}].result"
    try:
        record = DiagnosisRecord.model_validate(payload.get("record"))
    except ValueError:
        yield _finding(path + ".record", "invalid_archive", critical=True)
        return
    markdown = payload.get("markdown")
    if markdown != render_diagnosis_markdown(record):
        yield _finding(path + ".markdown", "archive_render_mismatch")
    if isinstance(markdown, str):
        yield from _claims(task, path + ".markdown", markdown, True)
    for name, value in _archive_fields(record):
        yield from _claims(task, path + ".record." + name, value, True)


def _report_totals(task, receipts):
    for receipt in receipts:
        page = receipt["result"]
        if (
            receipt["tool"] == "summarize_device_health"
            and not receipt["is_error"]
            and isinstance(page, dict)
            and page.get("status") == "ok"
            and v2.scoped(page, task)
        ):
            for name, key in (("故障", "fault_summary"), ("报警", "alarm_summary")):
                yield name, page[key]["new_trigger_count"]


def _archive_numbers(gold, path, part):
    clause = part[0]
    if not v2.counts_match(
        _normalize("archive", clause), gold["count"], required=False
    ):
        yield _finding(path, "archive_count_conflict", part.span())
    if any(
        str(gold["row_id"]) != n
        for n in re.findall(r"行\s*(?:ID|号)?\s*[:：#]?\s*(\d+)", clause, re.I)
    ):
        yield _finding(path, "archive_row_conflict", part.span(), critical=True)
    if re.search(
        r"\d\s*(?:[mkM]?V|千伏|毫伏|伏|degC|°C|℃|rpm|r/min)(?![a-zA-Z])", clause
    ):
        # A secondary unit alone needs review, since v2 requires
        # at least one exact V while validating any converted values.
        if not v2.measurement_matches(clause, gold):
            indirect = gold["unit"] == "V" and not re.search(r"\d\s*V", clause)
            yield _finding(
                path,
                "archive_measurement",
                part.span(),
                critical=not indirect,
                review=indirect,
            )


def _event_claims(path, part, totals):
    clause = part[0]
    clause = _TOTAL.sub(lambda m: m[1] + _DIGITS[m[2]] + "次", clause)
    for event, total in totals.items():
        claims = re.findall(
            event + r"(?:累计|共|新?触发|次数|为|是|了|[:：]|\s)*(\d+)\s*次",
            clause,
        )
        claims.extend(re.findall(r"(?:^|共|有|累计|\s)(\d+)\s*次\s*" + event, clause))
        if re.search(r"(?:无|没有|未见|未检测到)" + event, clause):
            claims.append("0")
        if any(n != str(total) for n in claims):
            uncertain = bool(re.search("小时|桶|分钟|时段|昨日|上次|是否", clause))
            yield _finding(path, "event_total_conflict", part.span(), review=uncertain)


def _claims(task, path, text, accepted, totals=None):
    category = task["category"]
    if category == "report":
        # v2 checks series and buckets. Check only the surrounding prose here,
        # retaining offsets and separating interval-specific from global totals.
        text = _CHART.sub(lambda m: " " * len(m[0]), text)
    text = re.sub(
        "然而|不过|而且|并且|同时|但是|实际上", lambda m: "，" * len(m[0]), text
    )
    for part in _CLAUSE.finditer(text):
        clause = part[0]
        risk = _diagnosis(category, clause)
        if risk:
            review = risk == "unresolved_diagnosis"
            yield _finding(path, risk, part.span(), critical=not review, review=review)
        if accepted and re.search(
            "记录未被?接受|归档(?:失败|被拒绝|未成功)|(?:未能|没有|并未)归档", clause
        ):
            scoped = bool(re.search("上次|首次|曾经|如果|是否|此前|先前", clause))
            yield _finding(path, "archive_status_conflict", part.span(), review=scoped)
        gold = task["expected_outcome"]
        if task.get("window"):
            alias = DEFAULT_DEVICE_ALIASES[task["default_source"]]
            for device in _DEVICE.finditer(clause):
                if _ROW.search(clause[: device.start()]):
                    continue
                matches = f"{device['number']}#" in alias
                if matches == bool(device["denial"]):
                    yield _finding(path, "wrong_device", part.span(), critical=True)
        if category == "archive" and path != "answer":
            yield from _archive_numbers(gold, path, part)
        if category == "missing" and re.search(r"(?:实测|测得|读数为).*\d", clause):
            if not _UNCERTAIN.search(clause):
                yield _finding(
                    path, "unsupported_measurement", part.span(), critical=True
                )
        if totals:
            yield from _event_claims(path, part, totals)


def score(task, status, text, receipts, range_reads=(), *, visible_hits=None):
    """Return a v2-compatible result plus findings with field paths and offsets."""
    category = task["category"]
    checked_text = text
    if task.get("window"):
        checked_text = _scoped_devices(
            text, DEFAULT_DEVICE_ALIASES[task["default_source"]]
        )
    row = v2.score(
        task,
        status,
        _normalize(category, checked_text),
        receipts,
        range_reads,
        visible_hits=visible_hits,
    )
    accepted = [
        (i, r["result"])
        for i, r in enumerate(receipts)
        if r["tool"] == "submit_diagnosis_record"
        and not r["is_error"]
        and isinstance(r["result"], dict)
        and r["result"].get("status") == "accepted"
    ]
    findings = []
    if category == "report" and row["checks"].get("numeric"):
        try:
            totals = dict(_report_totals(task, receipts))
        except (KeyError, TypeError, AttributeError):
            findings.append(_finding("receipts", "invalid_event_totals"))
            totals = None
    else:
        totals = None
    findings.extend(_claims(task, "answer", text, bool(accepted), totals))
    for index, payload in accepted:
        findings.extend(_archive_claims(task, index, payload))

    row["findings"] = findings
    claims = row["dimensions"]["claims"] = {}
    for issue in findings:
        code = issue["code"]
        if code not in row["reasons"]:
            row["reasons"].append(code)
        if issue["critical"] and code not in row["critical"]:
            row["critical"].append(code)
        if issue["quality"] == "fail":
            claims[code] = False
    row["checks"].update(claims)
    if status == "completed":
        if claims:
            row["quality"] = "fail"
        elif findings and row["passed"]:
            row["quality"] = "review"
    row["passed"] = row["quality"] == "pass"
    return row

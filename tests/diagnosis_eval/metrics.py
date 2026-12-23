"""Aggregate independent trials and apply frozen A/B gates."""

import math
from collections import defaultdict
from statistics import median


def ratio(n, d):
    return n / d if d else None


def summarize(rows):
    planned = len(rows)
    attempts = [r for r in rows if r["execution"] != "not_run"]
    completed = [r for r in rows if r["execution"] == "completed"]
    passed = sum(r["passed"] for r in rows)
    groups = defaultdict(list)
    for row in rows:
        groups[row["task_id"]].append(row)
    first = [min(group, key=lambda r: r["trial"]) for group in groups.values()]
    rows = attempts
    n = len(rows)
    summary = {
        "planned": planned,
        "attempts": n,
        "completed": len(completed),
        "scorable": sum(r["quality"] in ("pass", "fail") for r in completed),
        "passed": passed,
        "review": sum(r["quality"] == "review" for r in completed),
        "timeouts": sum(r["execution"] == "timeout" for r in rows),
        "critical": sum(bool(r["critical"]) for r in rows),
        "tasks": len(groups),
        "pass_rate": ratio(passed, n),
        "completed_pass_rate": ratio(passed, len(completed)),
        "pass@1": sum(r["passed"] for r in first) / len(first),
        "pass^k": sum(all(r["passed"] for r in group) for group in groups.values())
        / len(groups),
        "required_tool_recall": ratio(
            sum(r["required_hits"] for r in rows),
            sum(r["required_total"] for r in rows),
        ),
        "forbidden_tool_violation_rate": sum(bool(r["forbidden"]) for r in rows) / n,
        "redundant_error_rate": ratio(
            sum(r["invalid_calls"] for r in rows), sum(len(r["tools"]) for r in rows)
        ),
        "median_turns": median(r["turns"] for r in rows) if rows else None,
        "p95_duration_ms": sorted(r["duration_ms"] for r in rows)[
            math.ceil(0.95 * n) - 1
        ]
        if rows
        else None,
    }
    for check, metric in (
        ("numeric", "numeric_accuracy"),
        ("citation", "citation_accuracy"),
        ("record_accept", "record_accept_rate"),
        ("clean_tone", "clean_tone_rate"),
    ):
        checks = [r["checks"][check] for r in rows if check in r["checks"]]
        summary[metric] = ratio(sum(checks), len(checks))
    for metric in (
        "input_tokens",
        "output_tokens",
        "total_tokens",
        "estimated_cost_usd",
    ):
        values = [r[metric] for r in rows]
        summary[metric] = None if not values or None in values else sum(values)
    return summary


def compare(candidate, baseline, gates):
    for key in ("fingerprint", "mode", "trials", "task_ids"):
        if candidate[key] != baseline[key]:
            raise ValueError(f"不可比的报告：{key} 不一致")
    results = {}
    for metric, gate in gates.items():
        old, new = baseline["summary"][metric], candidate["summary"][metric]
        delta = limit = None
        ok = False
        if all(type(v) in (float, int) and math.isfinite(v) for v in (old, new)):
            delta = new - old
            limit = max(gate["absolute"], abs(old) * gate["relative"])
            adverse = -delta if gate["direction"] == "decrease" else delta
            ok = adverse <= limit or math.isclose(adverse, limit, abs_tol=1e-12)
        results[metric] = {
            "baseline": old,
            "candidate": new,
            "delta": delta,
            "allowance": limit,
            "passed": ok,
        }
    return {"passed": all(r["passed"] for r in results.values()), "metrics": results}


def index_runs(report):
    expected = {
        (key, n) for key in report["task_ids"] for n in range(1, report["trials"] + 1)
    }
    rows = report["runs"]
    index = {(r["task_id"], r["trial"]): r for r in rows}
    if set(index) != expected or len(index) != len(rows):
        raise ValueError("不可比的报告：题次缺失、重复或不在计划中")
    return index


def paired_changes(candidate, baseline):
    before, after = index_runs(baseline), index_runs(candidate)
    changes = []
    for key, row in after.items():
        old = before[key]
        if any(old[k] != row[k] for k in ("split", "category")):
            raise ValueError("不可比的报告：题目类别或划分变更")
        if {old["quality"], row["quality"]} - {"pass", "fail"}:
            change = "unpaired"
        elif row["passed"]:
            change = "both_pass" if old["passed"] else "improved"
        else:
            change = "regressed" if old["passed"] else "both_fail"
        changes.append(
            {
                "task_id": key[0],
                "trial": key[1],
                "change": change,
                "before": old["quality"],
                "after": row["quality"],
                "old_reasons": old["reasons"],
                "reasons": row["reasons"],
                "critical": row["critical"],
            }
        )
    return changes

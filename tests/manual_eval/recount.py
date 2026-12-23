"""Read-only audit of public v2 and section12. Only the standard library is needed."""

import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCHIVE_ARMS = ("default", "frozen_rrf", "rules_items", "fusion", "rerank")


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def lf_sha(path):
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def nearest(times, fraction):
    return sorted(times)[math.ceil(fraction * len(times)) - 1] if times else None


def within(rank, k=5):
    return rank is not None and 1 <= rank <= k


def loss(row):
    if row["is_error"]:
        return "execution_error"
    if row["status"] == "no_results":
        return "empty"
    if not within(row["retrieval_rank"]):
        return "incomplete_top5"
    return "supported" if within(row["support_rank"]) else "insufficient_excerpt"


def visible_rank(groups, visible):
    """Each group needs one alternative in a single visible hit at the right location."""

    def normalize(text):
        return " ".join(text.casefold().split())

    ranks = []
    for group in groups:
        for rank, hit in enumerate(visible[:5], 1):
            if any(
                hit[:3] == item[:3] and normalize(item[3]) in normalize(hit[3])
                for item in group
            ):
                ranks.append(rank)
                break
        else:
            return None
    return max(ranks, default=None)


def check(actual, expected, context):
    if actual != expected:
        raise ValueError(f"{context}: archive mismatch ({actual!r} vs {expected!r})")


def audit_rows(questions, rows, saved, *, section=False):
    check([r["id"] for r in rows], [q["id"] for q in questions], "case order")
    slices = defaultdict(list)
    failures = defaultdict(list)
    errors = Counter()
    for q, r in zip(questions, rows, strict=True):
        groups = q.get("evidence", [])
        if not r["is_error"]:
            check(visible_rank(groups, r["visible"]), r["support_rank"], q["id"])
        else:
            errors.update((r.get("failures") or {}).values())
        if q["slice"] == "lookup":
            slices["lookup"].append(r)
            continue
        slices["search"].append(r)
        slices[q["slice"]].append(r)
        if groups:
            slices["answerable"].append(r)
            if len(groups) > 1:
                slices["multiple"].append(r)
            if not section:
                failures[loss(r)].append(q["id"])
    searches = slices["search"]
    completed = sum(not r["is_error"] for r in searches)
    hard = slices["hard_negative"]
    checks = {
        "attempted": len(searches),
        "completed": completed,
        "answerable": len(slices["answerable"]),
        "zh_attempted": len(slices["zh_no_code"]),
        "lookup_attempted": len(slices["lookup"]),
        "lookup_passed": sum(
            not r["is_error"] and r["support_rank"] == 1 for r in slices["lookup"]
        ),
        "hard_attempted": len(hard),
        "hard_completed": sum(not r["is_error"] for r in hard),
        "hard_false_accept": sum(r["false_hit"] for r in hard),
        "p95_ms": nearest([r["ms"] for r in searches], 0.95),
    }
    details = {}
    for name in ("answerable", "zh_no_code", "multiple", "parameter", "compare"):
        group = slices[name]
        counts = {
            "total": len(group),
            "support5": sum(within(r["support_rank"]) for r in group),
        }
        if not section:
            counts.update(
                hit1=sum(r["retrieval_rank"] == 1 for r in group),
                hit5=sum(within(r["retrieval_rank"]) for r in group),
            )
            for route in ("rules", "vector", "union"):
                counts[route + "_hit20"] = sum(
                    r["candidate_hit20"][route] for r in group
                )
        details[name] = counts
    for name, prefix in (("answerable", ""), ("zh_no_code", "zh_")):
        for field, count in details[name].items():
            key = prefix + field.replace("rules_", "rule_")
            if key in saved:
                checks[key] = count
    for key, value in checks.items():
        check(value, saved[key], key)
    evaluable = completed > 0 and not saved["warmup"]["error"]
    return {
        **checks,
        "scope": len(slices["scope"]),
        "errors": dict(errors),
        "evaluable": evaluable,
        "slices": details if evaluable else None,
        "outcomes": dict(failures),
        "hard_false_ids": [r["id"] for r in hard if r["false_hit"]],
    }


def recount():
    archive = read_json(HERE / "blind_results_v2.json")
    data = HERE / "questions_v2.json"
    check(lf_sha(data), archive["dataset_sha256"], "public-v2")
    public = [q for q in read_json(data)["questions"] if q["split"] == "blind"]
    for q, case in zip(public, archive["cases"], strict=True):
        check(case["evidence"], q.get("evidence", []), q["id"])
        check(case["slice"], q["slice"], q["id"])
    results = {}
    for arm in ARCHIVE_ARMS:
        rows = [dict(c["arms"][arm], id=c["id"]) for c in archive["cases"]]
        results[arm] = audit_rows(public, rows, archive["arms"][arm])
    section = read_json(HERE / "section12_results.json")
    data = HERE / "section12_questions.json"
    check(lf_sha(data), section["questions_sha256_lf"], "section12")
    reruns = {}
    for version, runs in section["runs"].items():
        reruns[version] = {}
        for arm in ("rules_items", "fusion"):
            run = runs[arm]
            reruns[version][arm] = audit_rows(
                read_json(data),
                run["cases"],
                dict(run["summary"], warmup=run["warmup"]),
                section=True,
            )
    return {"public-v2": results, "section12": reruns}


if __name__ == "__main__":
    print(json.dumps(recount(), indent=2))

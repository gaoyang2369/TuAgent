"""Scoring for retrieval-v3. Keep execution, quality and comparison separate."""

from collections import Counter, defaultdict

if __package__:
    from .evaluate import evidence_matches, grade
    from .recount import nearest, within
else:
    from evaluate import evidence_matches, grade
    from recount import nearest, within


def execution_error(mode, case, payload, trace, result, requests):
    actual = payload.get("actual_mode")
    if payload.get("fallback_reason") or (actual and actual != mode):
        return "degraded"
    errors = [
        payload.get("vector_error"),
        *(payload.get("service_errors") or {}).values(),
        *(trace.get("failures") or {}).values(),
    ]
    for error in errors:
        if error:
            return error
    status = payload.get("status")
    if result.is_error or status in {
        "empty_index",
        "index_read_error",
        "vector_unavailable",
        "evidence_unavailable",
    }:
        return (
            "tool_timeout"
            if result.error_code == "tool_timeout"
            else (status or result.error_code or "tool_failure")
        )
    if status not in {
        "ok",
        "no_results",
        "not_found",
        "ambiguous_version",
        "ambiguous_code",
        "unsupported_series",
        "version_not_applicable",
    }:
        return "invalid_output"
    # Lookup and scope rejection precede ranking in the SDK.
    if case["slice"] == "lookup":
        return None
    if payload.get("requested_mode") != mode:
        return "mode_mismatch"
    if (
        not actual
        and case["slice"] in {"scope", "unknown", "scope_negative"}
        and status != "ok"
    ):
        return None
    if not actual or "rules" not in trace:
        return "route_missing"
    if mode in {"rrf", "evidence_rrf"} and (
        "vector" not in trace or not requests.get("embed")
    ):
        return "vector_route_missing"
    return None


def base_row(case, required, reason=None):
    return {
        "id": case["id"],
        "repeat": 1,
        "slice": case["slice"],
        "expected_status": case.get("status", "ok"),
        "expected_ids": required,
        "group_count": len(case.get("evidence", [])),
        "execution": "not_run",
        "quality": "not_applicable",
        "reason": reason,
        "ms": None,
        "usage": None,
        "candidate_ids": None,
        "visible_ids": None,
        "answer_ids": None,
        "archive_ids": None,
    }


def validate_hits(hits):
    if len(hits) > 5:
        raise ValueError("Too many visible hits")
    for hit in hits:
        # SDK _excerpt adds one truncation marker per clipped edge after slicing.
        text = hit["excerpt"]
        if not isinstance(text, str):
            raise TypeError("Invalid excerpt")
        text = text.removeprefix("…").removesuffix("…")
        if len(text) > 280 or len(text.split()) > 24:
            raise ValueError("Excerpt exceeds the frozen budget")


def score(row, case, payload, dataset, sources, trace):
    required = row["expected_ids"]
    validate_hits(payload.get("hits", []))
    scored = grade(case, payload, dataset, sources)
    hits = scored.pop("hits")[:5]
    lookup = case["slice"] == "lookup"
    routes = {
        key: [[h["passage_id"] for h in group[:20]] for group in trace[key]]
        for key in ("rules", "vector", "fused")
        if key in trace
    }
    candidates = {
        key: {sid for group in groups for sid in group}
        for key, groups in routes.items()
        if key != "fused"
    }
    candidates["union"] = set().union(*candidates.values())
    row["candidate_ids"] = routes
    row["candidate_hit20"] = {
        key: bool(required) and all(found.intersection(group) for group in required)
        for key, found in candidates.items()
    }
    row["decisions"] = [
        {k: item[k] for k in ("passage_id", "rank", "decision")}
        for item in trace.get("decisions", [])
    ]
    # Lookup returns a title with a citation, without a passage_id.
    row["visible_ids"] = [hit["passage_id"] for hit in hits] if not lookup else None
    if lookup and hits:
        row["lookup_reference"] = {
            "code": hits[0]["code"],
            "page": hits[0]["reference"]["pdf_page"],
        }
    groups = []
    for ids, labels in zip(required, case.get("evidence", []), strict=True):
        matched = [
            (i, h)
            for i, h in enumerate(hits, 1)
            if h["assessment"]["scope_ok"]
            and (
                h["passage_id"] in ids
                if not lookup
                else any(
                    evidence_matches(label, h, sources, require_phrase=False)
                    for label in labels
                )
            )
        ]
        groups.append(
            {
                "hit": next((i for i, _ in matched), None),
                "support": next(
                    (
                        i
                        for i, h in matched
                        if any(
                            evidence_matches(label, h, sources, require_phrase=True)
                            for label in labels
                        )
                    ),
                    None,
                ),
            }
        )
    row["groups"] = groups
    for field, target in (("hit", "retrieval_rank"), ("support", "support_rank")):
        ranks = [group[field] for group in groups]
        scored[target] = max(ranks) if ranks and all(ranks) else None
    scored["excerpt_insufficient"] = bool(
        scored["retrieval_rank"] and not scored["support_rank"]
    )
    row.update(scored)
    if scored["scope_failure"]:
        reason = "scope_failure"
    elif scored["false_hit"]:
        reason = "false_accept"
    elif not scored["status_ok"]:
        reason = (
            "false_refusal"
            if required and scored["status"] == "no_results"
            else "wrong_status"
        )
    elif required and not scored["retrieval_rank"]:
        reason = "incomplete_top5"
    elif required and not scored["support_rank"]:
        reason = "insufficient_excerpt"
    else:
        reason = None
    row.update(
        execution="completed", reason=reason, quality="fail" if reason else "pass"
    )
    return row


def fraction(n, d):
    return n / d if d else None


def counts(rows):
    attempted = [r for r in rows if r["execution"] != "not_run"]
    done = [r for r in attempted if r["execution"] == "completed"]
    passed = sum(r["quality"] == "pass" for r in done)
    return {
        "planned": len(rows),
        "attempted": len(attempted),
        "completed": len(done),
        "scorable": sum(r["quality"] in {"pass", "fail"} for r in done),
        "review": sum(r["quality"] == "review" for r in done),
        "passed": passed,
        "completion_rate": fraction(len(done), len(attempted)),
        "pass_per_attempt": fraction(passed, len(attempted)),
        "pass_per_completion": fraction(passed, len(done)),
    }


def summarize(rows):
    search = [r for r in rows if r["slice"] != "lookup"]
    times = [r["ms"] for r in search if r["execution"] != "not_run"]
    hard = [r for r in search if r["slice"] == "hard_negative"]
    accepted = sum(
        r.get("false_hit", False) for r in hard if r["execution"] == "completed"
    )
    scorable_accepted = sum(
        r["false_hit"]
        for r in hard
        if r["execution"] == "completed" and r["quality"] in {"pass", "fail"}
    )
    negative = counts(hard)
    negative.update(
        false_accept=accepted,
        false_accept_scorable=scorable_accepted,
        false_per_scorable=fraction(scorable_accepted, negative["scorable"]),
        false_per_attempt=fraction(accepted, negative["attempted"]),
        false_per_completion=fraction(accepted, negative["completed"]),
    )
    positive = [r for r in search if r["group_count"]]
    slices = {}
    for key, cases in (
        ("answerable", positive),
        ("zh_no_code", [r for r in positive if r["slice"] == "zh_no_code"]),
        ("multiple", [r for r in positive if r["group_count"] > 1]),
    ):
        slices[key] = {
            **counts(cases),
            **{
                route + "_hit20": sum(
                    r.get("candidate_hit20", {}).get(route, False) for r in cases
                )
                for route in ("rules", "vector", "union")
            },
            "hit1": sum(r.get("retrieval_rank") == 1 for r in cases),
            "hit5": sum(within(r.get("retrieval_rank")) for r in cases),
            "support5": sum(within(r.get("support_rank")) for r in cases),
        }
    return {
        "all": counts(rows),
        "search": counts(search),
        "lookup": counts([r for r in rows if r["slice"] == "lookup"]),
        "scope": counts(
            [r for r in search if r["slice"] in {"scope", "scope_negative"}]
        ),
        "hard_negative": negative,
        **slices,
        "p50_ms": nearest(times, 0.5),
        "p95_ms": nearest(times, 0.95),
        "timeouts": sum(r["execution"] == "timeout" for r in search),
        "degraded": sum(r["reason"] == "degraded" for r in search),
        "reasons": dict(Counter(r["reason"] for r in rows if r["reason"])),
        **{
            k: sum(r.get(k, False) for r in search)
            for k in (
                "wrong_code_at_1",
                "wrong_page_at_1",
                "wrong_code_in_5",
                "wrong_page_in_5",
                "scope_failure",
                "excerpt_insufficient",
            )
        },
    }


def paired(default, other):
    changes = defaultdict(list)
    for a, b in zip(default["cases"], other["cases"], strict=True):
        if (a["id"], a["repeat"]) != (b["id"], b["repeat"]):
            raise ValueError("Unpaired benchmark rows")
        bucket = "incomparable"
        if default["comparable"] and other["comparable"]:
            bucket = {
                ("pass", "pass"): "both_pass",
                ("pass", "fail"): "regression",
                ("fail", "pass"): "gain",
                ("fail", "fail"): "both_fail",
            }.get((a["quality"], b["quality"]), bucket)
        changes[bucket].append(a["id"])
    return dict(changes)

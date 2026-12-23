"""Audit frozen public labels and privately held draft questions without printing text."""

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

if __package__:
    from .benchmark_assets import file_sha
    from .evaluate import normalize
    from .evaluate_v2 import checksum, selection
    from .recount import read_json
else:
    from benchmark_assets import file_sha
    from evaluate import normalize
    from evaluate_v2 import checksum, selection
    from recount import read_json

SPLITS = ("dev", "public-v2", "section12", "regression")
# Different wording, including negative examples with no positive passage IDs.
FAMILIES = (
    ("b05", "J1"),
    ("b20", "J2"),
    ("D01", "D02", "R01", "J3"),
    ("H11", "J4"),
    ("H24", "R03", "J5"),
    ("n03", "J6"),
    ("D17", "J7"),
)
DISTRIBUTION = {
    "colloquial": 3,
    "multiple": 2,
    "similar_codes": 2,
    "cross_page": 1,
    "no_answer": 2,
    "version": 2,
}


def canonical(value):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", value).casefold())


def validate(case):
    groups = case.get("evidence", [])
    if bool(groups) != (case.get("status", "ok") == "ok"):
        raise ValueError("Inconsistent evidence and expected status")
    for group in groups:
        if not group:
            raise ValueError("Empty required group")
        for code, kind, page, phrase in group:
            if (
                not re.fullmatch("[AF][0-9]{5}", code)
                or not isinstance(page, int)
                or page < 1
                or not normalize(phrase)
                or kind
                not in {
                    "title",
                    "cause",
                    "remedy",
                    "diagnostic_value",
                    "cross_reference",
                }
            ):
                raise ValueError("Invalid evidence alternative")
    return groups


def key_set(case, pdf_sha):
    keys = {("family", case["group"])}
    if query := canonical(case.get("query", "")):
        keys.add(("query", query))
    for group in case.get("evidence", []):
        for code, kind, page, phrase in group:
            keys.add(("location", pdf_sha, code, kind, page))
            keys.add(("phrase", canonical(phrase)))
    return keys


def public_audit(datasets, pages=None):
    by_key = defaultdict(set)
    seen = {}
    result = {}
    missing = []
    for split, data in datasets.items():
        questions = data["questions"]
        groups = {}
        damaged = []
        for q in questions:
            qid = q["id"]
            if qid in seen:
                raise ValueError("Duplicate question ID")
            seen[qid] = split
            labels = validate(q)
            groups[qid] = [len(g) for g in labels]
            if "????" in q.get("query", ""):
                damaged.append(qid)
            for key in key_set(q, data["pdf_sha256"]):
                by_key[key].add(qid)
            if pages is not None:
                for i, group in enumerate(labels, 1):
                    for j, (_, _, page, text) in enumerate(group, 1):
                        if normalize(text) not in pages.get(page, ""):
                            missing.append([qid, i, j, page])
        result[split] = {
            "sha256": checksum(data),
            "total": len(questions),
            "slices": dict(Counter(q["slice"] for q in questions)),
            "groups": sum(map(len, groups.values())),
            "alternatives": sum(sum(ns) for ns in groups.values()),
            "alternatives_per_group": groups,
            "damaged": damaged,
            "rejection_status": dict(
                Counter(q["status"] for q in questions if not q.get("evidence"))
            ),
        }
    for family in FAMILIES:
        if not set(family).issubset(seen):
            raise ValueError("Public family missing")
        by_key["reviewed_intent", family[0]].update(family)
    overlaps = defaultdict(set)
    for key, ids in by_key.items():
        for a, b in combinations(sorted(ids), 2):
            overlaps[a, b].add(key[0])
    return {
        "splits": result,
        "pdf_checked": pages is not None,
        "missing": missing,
        "overlaps": [
            {"ids": [a, b], "cross_split": seen[a] != seen[b], "signals": sorted(keys)}
            for (a, b), keys in sorted(overlaps.items())
        ],
    }


def draft_audit(draft, datasets):
    """A draft cannot become a frozen benchmark by passing structural checks."""
    if draft["version"] != "holdout-v3-draft-1" or draft["status"] != "draft":
        raise ValueError("Unknown draft")
    questions = draft["questions"]
    distribution = Counter(q["category"] for q in questions)
    if distribution != DISTRIBUTION:
        raise ValueError("Unexpected category distribution")
    public_ids = set()
    used = set()
    for data in datasets.values():
        for case in data["questions"]:
            public_ids.add(case["id"])
            used.update(key_set(case, data["pdf_sha256"]))
    for q in questions:
        if (
            set(q) != {"id", "group", "category", "query"}
            or q["id"] in public_ids
            or not q["group"].strip()
            or not canonical(q["query"])
        ):
            raise ValueError("Invalid draft ID, fields or question")
        keys = key_set(q, None)
        if used.intersection(keys):
            raise ValueError("Draft overlaps a known group or wording")
        used.update(keys)
        public_ids.add(q["id"])
    return {
        "version": draft["version"],
        "status": "draft",
        "sha256": checksum(draft),
        "distribution": dict(distribution),
        "pending_review": len(questions),
        "eligible": False,
    }


def pdf_pages(path, datasets):
    from pypdf import PdfReader

    if {data["pdf_sha256"] for data in datasets.values()} != {file_sha(path)}:
        raise ValueError("PDF mismatch")
    pdf = PdfReader(path)
    numbers = {
        item[2]
        for data in datasets.values()
        for q in data["questions"]
        for group in q.get("evidence", [])
        for item in group
    }
    return {
        n: normalize(pdf.pages[n - 1].extract_text(extraction_mode="layout"))
        for n in numbers
        if n <= len(pdf.pages)
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--draft", type=Path)
    args = parser.parse_args()
    datasets = {s: selection(s, None) for s in SPLITS}
    pages = pdf_pages(args.pdf, datasets) if args.pdf else None
    audit = public_audit(datasets, pages)
    if args.draft:
        audit["draft"] = draft_audit(read_json(args.draft), datasets)
    print(json.dumps(audit, indent=2))
    return int(bool(audit["missing"]))


if __name__ == "__main__":
    raise SystemExit(main())

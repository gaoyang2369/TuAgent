"""Single-process, offline ablation of two SDK selection steps on frozen rule arms."""

import argparse
import asyncio
import json
from contextlib import ExitStack, contextmanager
from itertools import zip_longest
from pathlib import Path
from unittest.mock import patch

from manual_eval import evaluate_v2
from manual_eval.benchmark_assets import file_sha
from tuagent.manual import tools
from tuagent.manual.evidence import QuestionEvidence, _features, segments
from tuagent.manual.tools import _hit


def diverse(group):
    # Default interleaves ranked tuples. Evidence rules interleave accepted hits.
    first, later = [], []
    seen = set()
    for item in group[:20]:
        code = (item if isinstance(item, dict) else item[2])["code"]
        (later if code in seen else first).append(item)
        seen.add(code)
    return first + later + group[20:]


def interleave(*groups):
    return zip_longest(*(diverse(group) for group in groups))


def best_clause(question, title, text, original):
    if question.params or question.numbers or question.attribute:
        return original
    # Only switch for a strict increase in query anchors beyond the heading.
    anchors = question.features - _features(title)
    best = original
    score = max(1, len(anchors & _features(original)))
    for part in segments(text):
        if len(part) > 280 or len(part.split()) > 24:
            continue
        overlap = len(anchors & _features(part))
        if overlap > score:
            best, score = part, overlap
    return best


def clause_hit(item, args, plan, *, excerpt=None):
    hit = _hit(item, args, plan, excerpt=excerpt)
    codes, query = tools.search_codes(args.query, args.code, args.limit)
    if not codes:
        hit["excerpt"] = best_clause(
            QuestionEvidence(query), hit["title"], item[2]["text"], hit["excerpt"]
        )
    return hit


@contextmanager
def variant(name):
    # Both seams are downstream of candidate tracing and acceptance decisions.
    with ExitStack() as stack:
        if name in ("rank", "both"):
            stack.enter_context(patch.object(tools, "zip_longest", interleave))
        if name in ("excerpt", "both"):
            stack.enter_context(patch.object(tools, "_hit", clause_hit))
        yield


def compare(original, changed, *, fixed_order):
    for arm in original["arms"]:
        before = original["arms"][arm]["cases"]
        after = changed["arms"][arm]["cases"]
        for a, b in zip(before, after, strict=True):
            keys = ["id", "repeat", "candidate_ids", "decisions", "status"]
            if fixed_order:
                keys.append("visible_ids")
            for key in keys:
                if a[key] != b[key]:
                    raise ValueError((arm, a["id"], key))


async def run(args):
    args.arms = ("default", "rules_items")
    args.embedding_threads = None
    dataset = evaluate_v2.selection(args.split, None)
    args.out.mkdir(parents=True, exist_ok=False)
    reports = {}
    for name in ("original", "rank", "excerpt", "both"):
        with variant(name):
            report = await evaluate_v2.benchmark(args, dataset)
        report["selection"] = {"variant": name, "sha256": file_sha(__file__)}
        path = args.out / f"{name}.json"
        with path.open("x", encoding="utf8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
        if not all(a["comparable"] for a in report["arms"].values()):
            raise RuntimeError(f"Incomparable arm in {path}")
        reports[name] = report
        print(name, report["run_id"])
    compare(reports["original"], reports["rank"], fixed_order=False)
    compare(reports["original"], reports["excerpt"], fixed_order=True)
    compare(reports["rank"], reports["both"], fixed_order=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        choices=("dev", "public-v2", "regression", "section12"),
        required=True,
    )
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--index-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))

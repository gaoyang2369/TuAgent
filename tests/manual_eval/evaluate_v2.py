"""Run retrieval-v3 on public frozen inputs through the SDK manual tools."""

import argparse
import asyncio
import hashlib
import json
import os
import platform
import subprocess
import time
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

import tuagent
from tuagent import ToolCall, ToolRegistry
from tuagent.manual import EvidenceOptions, RankingOptions, register_manual_tools
from tuagent.tools import ToolExecutor

if __package__:
    from .benchmark_assets import shared_assets, vector_assets
    from .benchmark_metrics import base_row, execution_error, paired, score, summarize
    from .recount import lf_sha, read_json
else:
    from benchmark_assets import shared_assets, vector_assets
    from benchmark_metrics import base_row, execution_error, paired, score, summarize
    from recount import lf_sha, read_json

HERE = Path(__file__).parent
DATA = HERE / "questions_v2.json"
PROTOCOL = HERE / "protocol_v2.json"
ARMS = {
    "default": "hybrid_concepts",
    "frozen_rrf": "rrf",
    "rules_items": "evidence_rules",
    "fusion": "evidence_rrf",
}


VECTOR_ARMS = {"frozen_rrf", "fusion"}
EVIDENCE = EvidenceOptions(depth=20, min_anchors=2, fallback=False)
RANKING = RankingOptions(
    depth=12,
    rrf_k=20,
    vector_weight=1.5,
    vector_min_similarity=0.70,
    rrf_min_similarity=0.75,
)
WARM = {"id": "warm", "slice": "warmup", "query": "减速时直流母线过压有哪些原因？"}


class CountedEmbedder:
    def __init__(self, source):
        self.source = source
        self.model = source.model
        self.counts = Counter()
        self.ms = Counter()

    def reset(self):
        self.counts.clear()
        self.ms.clear()

    def _call(self, key, callback, *args):
        self.counts[key] += 1
        start = time.perf_counter()
        try:
            return callback(*args)
        finally:
            self.ms[key] += (time.perf_counter() - start) * 1000

    def digest(self):
        self.live_digest = self._call("tags", self.source.digest)
        return self.live_digest

    def embed(self, texts):
        return self._call("embed", self.source.embed, texts)


def reg_cases():
    original = read_json(HERE / "questions.json")
    translations = read_json(HERE / "v1_translations.json")
    cases = [
        dict(case, split="regression", id=case["id"].upper())
        for case in original["questions"]
    ]
    cases += [
        dict(case, id=case["id"] + "-en", query=translations[case["id"]], slice="en")
        for case in list(cases)
        if case["id"] in translations
    ]
    cases.extend(
        (
            {
                "id": "R01",
                "group": "regression-cause",
                "query": "F30002 有哪些可能的原因？",
                "slice": "code",
                "evidence": [
                    [["F30002", "cause", 905, "motor regenerates too much energy."]]
                ],
            },
            {
                "id": "R02",
                "group": "regression-param",
                "query": "p2177 表示什么？",
                "slice": "parameter",
                "evidence": [
                    [
                        [
                            "F07900",
                            "cross_reference",
                            885,
                            "p2177 (Motor blocked delay time)",
                        ],
                        ["F07900", "cause", 885, "time specified in p2177"],
                    ]
                ],
            },
            {
                "id": "R03",
                "group": "regression-prices",
                "query": "比较 A07910 与 F07011 的上门维修价格",
                "slice": "hard_negative",
                "status": "no_results",
            },
        )
    )
    for case in cases:
        if case["slice"] in {"domain_no_answer", "unrelated"}:
            case["slice"] = "hard_negative"
    return [dict(case, split="regression") for case in cases]


def checksum(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def selection(split, ids):
    dataset = read_json(DATA)
    if split == "regression":
        questions = reg_cases()
    elif split == "section12":
        questions = read_json(HERE / "section12_questions.json")
    else:
        key = "blind" if split == "public-v2" else split
        questions = [c for c in dataset["questions"] if c["split"] == key]
    selected = [c for c in questions if not ids or c["id"] in ids]
    if not selected or (ids and len(selected) != len(ids)):
        raise ValueError("Unknown or duplicate case for split")
    dataset["questions"] = selected
    return dataset


def git_info():
    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=HERE, stderr=subprocess.DEVNULL
        )

    try:
        status = git("status", "--porcelain")
        return {
            "commit": git("rev-parse", "HEAD").decode().strip(),
            "dirty": bool(status),
            "diff_sha256": hashlib.sha256(git("diff", "HEAD") + status).hexdigest(),
        }
    except (OSError, subprocess.CalledProcessError):
        return {"unavailable": True}


def parameters(arm, threads):
    config = {
        "mode": ARMS[arm],
        "fallback_to_rules": False,
        "limit": 5,
        "candidate_budget": 20,
        "warmup_requests": 1,
    }
    if arm == "frozen_rrf":
        config["ranking"] = asdict(RANKING)
    if arm in {"fusion", "rules_items"}:
        config["evidence"] = asdict(EVIDENCE)
    if arm == "fusion":
        config["ranking"] = {"depth": EVIDENCE.depth, "rrf_k": 20, "vector_weight": 1}
    if arm in VECTOR_ARMS:
        config["embedding"] = {
            "timeout_seconds": 10,
            "threads": threads,
            "digest_ttl_seconds": 0,
            "circuit_threshold": 3,
            "circuit_recovery_seconds": 60,
        }
    return config


async def run_arm(arm, settings, index, dataset, checked, errors, client):
    mode = ARMS[arm]
    labels, sources = checked[1:] if checked else ({}, {})
    warm = None
    rows = []
    counted = CountedEmbedder(client) if client else None
    if not errors:
        if (arm in VECTOR_ARMS) != bool(counted):
            raise ValueError("Invalid embedder for benchmark arm")
        registry = ToolRegistry()
        register_manual_tools(
            registry,
            index_dir=index,
            mode=mode,
            evidence=EVIDENCE,
            embedder=counted,
            ranking=RANKING,
            trace_candidates=True,
            fallback_to_rules=False,
            digest_ttl_seconds=0,
            circuit_failure_threshold=3,
            circuit_recovery_seconds=60,
        )
        executor = ToolExecutor(registry)

    async def invoke(case):
        if counted:
            counted.reset()
        tool = case.get("tool", "search_manual")
        args = dict(dataset["scope"])
        if tool == "search_manual":
            args.update(
                query=case["query"], section=dataset["section"], limit=settings["limit"]
            )
        args.update(case.get("args", {}))
        start = time.perf_counter()
        result = await executor.execute(
            ToolCall(case["id"], tool, json.dumps(args, ensure_ascii=False))
        )
        ms = round((time.perf_counter() - start) * 1000, 3)
        try:
            payload = json.loads(result.content)
        except json.JSONDecodeError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        trace = (result.details or {}).get("ranking_diagnostics", {})
        requests = dict(counted.counts) if counted else {}
        error = execution_error(mode, case, payload, trace, result, requests)
        row = base_row(case, labels.get(case["id"], []), error)
        row.update(
            status=payload.get("status"),
            requested_mode=None if tool == "lookup_drive_code" else mode,
            actual_mode=payload.get("actual_mode"),
            fallback=payload.get("fallback_reason"),
            ms=ms,
            requests=requests,
            http_ms={
                k: round(v, 3) for k, v in (counted.ms if counted else {}).items()
            },
        )
        if error:
            row["execution"] = (
                "timeout" if "timeout" in error else "infrastructure_failure"
            )
        elif case is WARM:
            row["execution"] = "completed"
        else:
            try:
                score(row, case, payload, dataset, sources, trace)
            except (KeyError, ValueError, TypeError, IndexError):
                row.update(execution="infrastructure_failure", reason="invalid_output")
        if row["execution"] == "completed" and "????" in case.get("query", ""):
            row.update(quality="review", reason="damaged_query")
        return row

    if not errors:
        warm = await invoke(WARM)
        if warm["reason"]:
            errors = [warm["reason"]]
    for case in dataset["questions"]:
        if errors:
            rows.append(base_row(case, labels.get(case["id"]), errors[0]))
        else:
            rows.append(await invoke(case))
    issues = sorted({r["reason"] for r in rows if r["execution"] != "completed"})
    return {
        "settings": settings,
        "warmup": warm,
        "errors": errors or issues,
        "live_digest": getattr(counted, "live_digest", None),
        "comparable": not errors and not issues,
        "summary": summarize(rows),
        "cases": rows,
    }


async def benchmark(args, dataset):
    protocol = read_json(PROTOCOL)
    expected = {
        key: protocol[key]
        for key in (
            "pdf_sha256",
            "corpus_sha256",
            "matrix_sha256",
            "embedding_model",
            "embedding_digest",
        )
    }
    report = {
        "version": "retrieval-v3",
        "scorer": "all-groups-v3.1",
        "protocol": protocol["version"],
        "run_id": uuid.uuid4().hex,
        "utc": datetime.now(UTC).isoformat(),
        "git": git_info(),
        "python": platform.python_version(),
        "hardware": {"arch": platform.machine(), "logical_cpus": os.cpu_count()},
        "sdk_manual_sha256": checksum(
            {
                p.name: lf_sha(p)
                for p in (Path(tuagent.__file__).parent / "manual").glob("*.py")
            }
        ),
        "scorer_sha256": checksum(
            [
                lf_sha(HERE / name)
                for name in (
                    "evaluate.py",
                    "benchmark_metrics.py",
                    "evaluate_v2.py",
                    "benchmark_assets.py",
                    "recount.py",
                )
            ]
        ),
        "source_sha256_lf": {
            f: lf_sha(HERE / f)
            for f in (
                ["questions_v2.json"]
                + {
                    "section12": ["section12_questions.json"],
                    "regression": ["questions.json", "v1_translations.json"],
                }.get(args.split, [])
            )
        },
        "warmup_sha256": checksum(WARM),
        "limits": {
            "excerpt_words": 24,
            "excerpt_characters": 280,
            "tool_timeout": None,
        },
        "split": args.split,
        "case_ids": [q["id"] for q in dataset["questions"]],
        "repeats": 1,
        "dataset_sha256": checksum(dataset),
        "protocol_sha256": lf_sha(PROTOCOL),
        "scope": dataset["scope"],
        "expected": expected,
        "assets": {},
        "variable": "retrieval_arm",
        "cache": "per-arm SDK index only, no query cache",
        "tools": ["search_manual", "lookup_drive_code"],
        "generation": "not_applicable",
        "cost": None,
        "arms": {},
    }
    freeze = read_json(HERE / "freeze_v2.json")
    errors = []
    if report["protocol_sha256"] != freeze["protocol_sha256"]:
        errors.append("protocol_mismatch")
    if args.split == "regression" and checksum(selection("regression", None)) != (
        "ba934cd314c842279e509484c61e4362167e74be2528709244750e2748e45930"
    ):
        errors.append("regression_mismatch")
    if lf_sha(DATA) != protocol["dataset_sha256_lf"]:
        errors.append("dataset_mismatch")
    if (
        args.split == "section12"
        and lf_sha(HERE / "section12_questions.json")
        != read_json(HERE / "section12_results.json")["questions_sha256_lf"]
    ):
        errors.append("section12_mismatch")
    checked = None
    if not errors:
        errors, checked = shared_assets(
            args.pdf, args.index_dir, dataset, protocol, report["assets"]
        )
    for arm in args.arms:
        settings = parameters(arm, args.embedding_threads)
        client = None
        problems = list(errors)
        actual = {}
        if arm in VECTOR_ARMS:
            url = os.environ.get("OLLAMA_BASE_URL", "").strip()
            if not url:
                problems.append("embedding_not_configured")
            if not problems:
                error, client = vector_assets(
                    args.index_dir,
                    checked[0],
                    protocol,
                    url,
                    os.environ.get("EMBEDDING_MODEL", protocol["embedding_model"]),
                    settings["embedding"],
                    actual,
                )
                if error:
                    problems.append(error)
        result = await run_arm(
            arm, settings, args.index_dir, dataset, checked, problems, client
        )
        result["vector_assets"] = actual or None
        report["arms"][arm] = result
    arms = report["arms"]
    if "default" in arms:
        report["paired_vs_default"] = {
            arm: paired(arms["default"], result)
            for arm, result in arms.items()
            if arm != "default"
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        choices=("dev", "regression", "public-v2", "section12", "new"),
        default="dev",
    )
    parser.add_argument(
        "--arms", nargs="+", choices=tuple(ARMS), default=["rules_items"]
    )
    parser.add_argument("--case", nargs="+")
    parser.add_argument("--embedding-threads", type=int, default=24)
    parser.add_argument("--index-dir", type=Path, default=Path(".manual/index"))
    parser.add_argument(
        "--pdf", type=Path, default=Path(".manual/g120-cu240be-2-0223-en.pdf")
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.split == "new":
        args.split = "section12"  # Historical spelling. This set is public.
    if not 1 <= args.embedding_threads <= 256 and VECTOR_ARMS.intersection(args.arms):
        parser.error("Embedding threads must be between 1 and 256")
    if len(set(args.arms)) != len(args.arms):
        parser.error("Duplicate arm")
    try:
        dataset = selection(args.split, args.case)
    except ValueError as exc:
        parser.error(str(exc))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        out = args.out.open("x", encoding="utf8")
    except FileExistsError:
        parser.error("Choose a new output path")
    with out:
        report = asyncio.run(benchmark(args, dataset))
        json.dump(report, out, ensure_ascii=False, indent=2)
        out.write("\n")
    for arm, result in report["arms"].items():
        print(
            json.dumps(
                {"arm": arm, "errors": result["errors"], **result["summary"]["all"]}
            )
        )
    return 0 if all(r["comparable"] for r in report["arms"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())

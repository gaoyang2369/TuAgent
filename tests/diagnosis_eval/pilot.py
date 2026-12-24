"""Offline integration of the candidate judges and masked scenario trials."""

import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fakes import ScriptedModel
from tuagent import ModelReply, ModelToolResult
from tuagent.diagnosis import build_diagnosis_agent, tool_receipts

from . import replay, shadow
from .fixtures import build_index, digest
from .masking import MaskedProvider
from .runner import revision
from .scenarios import card_for, cases, manifest_for
from .smoke import answer, batch, call, views


def review_queue(path):
    """Blind worksheet from the validated synthetic package, without suggested labels."""

    def worksheet(task, status, text, receipts, range_reads, *, visible_hits):
        sample = {
            "question": task["prompt"],
            "device": task["default_source"],
            "window": task["window"],
            "status": status,
            "answer": text,
            "receipts": receipts,
            "range_reads": range_reads,
            "visible_hits": visible_hits,
        }
        raw = json.dumps(sample, ensure_ascii=False, sort_keys=True).encode()
        sample.update(
            sample_id=hashlib.sha256(raw).hexdigest(), decision=None, reason=None
        )
        return sample

    entries = replay.rescore(path, worksheet)
    return {entry["case"]: entry["result"] for entry in entries}


def compare_judges(path):
    """Run both judges against the same captured bytes. No fresh generations."""
    rows = []
    before = replay.rescore(path)
    after = replay.rescore(path, shadow.score)
    for old, new in zip(before, after, strict=True):
        if old["case"] != new["case"] or old["result"]["quality"] != old["v2"]:
            raise ValueError("冻结原判已漂移")
        result = new["result"]
        rows.append(
            {
                "case": old["case"],
                "task_id": old["task_id"],
                "reference": old["reference"],
                "v2": old["v2"],
                "shadow": result["quality"],
                "reasons": result["reasons"],
                "critical": result["critical"],
                "findings": result["findings"],
            }
        )

    def matrix(key):
        return {
            label: {
                outcome: sum(
                    r["reference"] == label and r[key] == outcome for r in rows
                )
                for outcome in ("pass", "fail", "review")
            }
            for label in ("pass", "fail")
        }

    return {
        "labels": "candidate",
        "input_sha256": replay.FROZEN_SHA256,
        "judges": {"v2": digest("scorer.py"), shadow.VERSION: digest("shadow.py")},
        "matrices": {key: matrix(key) for key in ("v2", "shadow")},
        "rows": rows,
    }


@dataclass
class RequestBudget:
    """Sequential batch. Reserve before dispatch. An unknown charge stops the batch."""

    requests_left: int
    micro_usd_left: int
    max_request_micro_usd: int
    input_per_million: int = 0
    output_per_million: int = 0
    stopped: str | None = None

    def __post_init__(self):
        for name, value in asdict(self).items():
            if name != "stopped" and (type(value) is not int or value < 0):
                raise ValueError("预算和测试单价必须为非负整数")

    def can_start(self):
        if not self.stopped:
            if not self.requests_left:
                self.stopped = "request_cap"
            elif self.micro_usd_left < self.max_request_micro_usd:
                self.stopped = "cost_cap"
        return self.stopped is None

    def settle(self, usage):
        if usage is None:
            self.stopped = "usage_unknown"
            return None
        amount = (
            usage.prompt_tokens * self.input_per_million
            + usage.completion_tokens * self.output_per_million
        )
        self.micro_usd_left -= amount
        if amount > self.max_request_micro_usd:
            self.stopped = "reservation_exceeded"
        return amount


class Meter:
    def __init__(self, provider, budget):
        self.provider = provider
        self.budget = budget
        self.requests = []

    async def stream(self, request):
        if not self.budget.can_start():
            raise RuntimeError("batch budget exhausted")
        self.budget.requests_left -= 1
        row = {
            "visible": [
                m.tool_call_id
                for m in request.messages
                if isinstance(m, ModelToolResult)
            ],
            "usage": None,
            "micro_usd": None,
        }
        self.requests.append(row)
        try:
            async for event in self.provider.stream(request):
                if isinstance(event, ModelReply):
                    row["usage"] = asdict(event.usage) if event.usage else None
                    row["micro_usd"] = self.budget.settle(event.usage)
                yield event
        finally:
            if row["usage"] is None:
                self.budget.stopped = "usage_unknown"


def inspection(window):
    """Technical smoke only. Read both event types, then evidence near the latest trip."""

    def scan(request):
        name = next(
            t.parameters["properties"]["table_name"]["enum"][0]
            for t in request.tools
            if t.name == "find_code_events"
        )
        args = {
            "table_name": name,
            "start_ms": window.start_ms,
            "end_ms": window.end_ms,
        }
        return batch(
            *(
                call("find_code_events", dict(args, code_field=key), key)
                for key in ("fault_code", "alarm_code")
            ),
            call(
                "summarize_telemetry",
                dict(
                    args, fields=["speed_actual"], metrics=["min"], bucket_seconds=14400
                ),
            ),
        )

    query = {}

    def inspect(request):
        page = views(request)["fault_code"]
        trigger = page["latest_confirmed_trigger"]
        args = {
            "table_name": page["source"]["table_name"],
            "fields": [
                "speed_actual",
                "speed_setpoint",
                "torque_actual",
                "actual_power",
                "dc_voltage",
                "motor_temp",
                "motor_load_rate",
                "current_actual",
                "fault_code",
                "alarm_code",
            ],
        }
        calls = []
        if trigger:
            t = trigger["trigger"]["timestamp_ms"]
            args.update(mode="window", start_ms=t - 30000, end_ms=t + 30001)
            calls.append(
                call(
                    "search_manual",
                    {
                        "device_series": "SINAMICS G120",
                        "code": trigger["code"],
                        "query": "原因",
                    },
                )
            )
        else:
            # Locate a speed deviation without knowing its timestamp.
            stats = views(request)["summarize_telemetry"]["buckets"][0]
            t = stats["signals"]["speed_actual"]["min"]["timestamp_ms"]
            args.update(mode="window", start_ms=t - 30000, end_ms=t + 30001)
        alarms = views(request)["alarm_code"]["events"]
        if alarms:
            point = alarms[-1]["trigger"] or alarms[-1]["first_observed"]
            at = point["timestamp_ms"]
            calls.append(
                call(
                    "query_telemetry",
                    dict(args, start_ms=at - 3000, end_ms=at + 3001),
                    "alarm_point",
                )
            )
        # Force the same paging boundary even when more rows fit in a single reply.
        query.update(args, limit=11)
        return batch(call("query_telemetry", query), *calls)

    def next_page(request):
        first = views(request)["query_telemetry"]
        cursor = first["page"]["next_cursor"]
        if not cursor:
            raise ValueError("expected a second page")
        return batch(call("query_telemetry", dict(query, cursor=cursor), "page2"))

    return ScriptedModel(
        scan, inspect, next_page, answer("仅验证离线工具链，不评价诊断。")
    )


def check_view(case, request):
    """Inspect what reached the last masked request, never the raw tool history."""
    data = views(request)
    observed = [
        {
            "code": e["code"],
            "row_id": e["trigger"]["id"],
            "timestamp_ms": e["trigger"]["timestamp_ms"],
        }
        for field in ("alarm_code", "fault_code")
        for e in data[field]["events"]
        if e["trigger"]
    ]
    pages = [data["query_telemetry"], data["page2"]]
    points = [r for page in pages for r in page["data"]]
    ids = [r["id"] for r in points]
    expected = card_for(case)["triggers"]
    checks = {
        "events": observed == expected,
        "complete_pages": (
            not pages[-1]["page"]["next_cursor"]
            and len(ids) == len(set(ids)) == pages[0]["coverage"]["points"]
            and len({r["timestamp_ms"] for r in points}) == 21
        ),
    }
    trip = data["fault_code"]["latest_confirmed_trigger"]
    if trip:
        checks["cause_visible"] = any(
            h["code"] == trip["code"] and h["kind"] == "cause" and h["excerpt"]
            for h in data["search_manual"]["hits"]
        )
    variant = case.variant_id == "variant"
    by_id = {p["id"]: p for p in points}
    if case.group_id == "S01":
        checks["power"] = by_id[9992]["valid"]["actual_power"] != variant
        checks["trigger_voltage"] = by_id[10000]["values"]["dc_voltage"] == 804
    elif case.group_id == "S02":
        checks["torque"] = by_id[9994]["valid"]["torque_actual"] != variant
    elif case.group_id == "S03":
        target = 9960 if variant else 9800
        checks["alarm_point"] = any(
            r["id"] == target and r["values"]["motor_temp"] == (88 if variant else 80)
            for r in data["alarm_point"]["data"]
        )
    else:
        checks["codes"] = all(
            by_id[i]["valid"][field] != variant
            for i in range(9992, 10001, 2)
            for field in ("fault_code", "alarm_code")
        )
    return checks


async def run_trials(
    index, budget, *, trials=1, controls=False, seed=17, factory=inspection
):
    if trials < 1:
        raise ValueError("重复次数必须为正")
    suite = cases(include_controls=controls)
    rows = []
    for trial in range(1, trials + 1):
        for case in suite:
            row = {
                "case": case.id,
                "trial": trial,
                "execution": "not_run",
                "quality": "na",
                "requests": [],
                "tools": [],
                "error": None,
            }
            rows.append(row)
            if not budget.can_start():
                row["error"] = budget.stopped
                continue
            source = case.source()
            window = case.window
            meter = Meter(factory(window), budget)
            # The same presentation seed for both sides. No trial identifiers in the prompt.
            mask = MaskedProvider(meter, window.table_name, seed=seed + trial)
            agent = build_diagnosis_agent(
                mask,
                index,
                window=window,
                source=source,
                clock_ms=lambda: source.clock_ms,
                allowed_sources=[window.table_name],
                enable_diagnosis_record=False,
            )
            result = await agent.run(case.prompt)
            receipts = tool_receipts(agent.history)
            row["requests"] = meter.requests
            row["tools"] = [r["tool"] for r in receipts]
            if mask.rejected:
                budget.stopped = "masking_error"
            if any(
                isinstance(r["result"], dict) and r["result"].get("fallback_reason")
                for r in receipts
            ):
                budget.stopped = "retrieval_fallback"
            row["error"] = budget.stopped or result.error_code
            if not row["error"] and any(r["is_error"] for r in receipts):
                row["error"] = "tool_error"
            if (
                factory is inspection
                and not row["error"]
                and result.status == "completed"
            ):
                try:
                    row["visible_checks"] = check_view(
                        case, meter.provider.requests[-1]
                    )
                    if not all(row["visible_checks"].values()):
                        row["error"] = "evidence_mismatch"
                except (ValueError, KeyError, IndexError, TypeError):
                    row["error"] = "missing_evidence"
            if row["error"] in {"missing_evidence", "evidence_mismatch"}:
                row.update(execution="completed", quality="fail")
            elif result.status == "completed" and not row["error"]:
                row.update(execution="completed", quality="review")
            else:
                row["execution"] = (
                    "timeout" if result.error_code == "run_timeout" else "infra_error"
                )
    return rows


def summarize(rows):
    attempted = [r for r in rows if r["execution"] != "not_run"]
    done = [r for r in rows if r["execution"] == "completed"]
    calls = [c for r in rows for c in r["requests"]]
    costs = [c["micro_usd"] for c in calls]
    groups = {}
    for row in rows:
        groups.setdefault(row["case"], []).append(row["execution"] == "completed")
    return {
        "planned": len(rows),
        "attempts": len(attempted),
        "completed": len(done),
        "review": sum(r["quality"] == "review" for r in done),
        "cases": len(groups),
        "all_trials_completed": sum(map(all, groups.values())),
        "evidence_failures": sum(
            r["error"] in {"missing_evidence", "evidence_mismatch"} for r in rows
        ),
        "requests": len(calls),
        "micro_usd": sum(costs) if costs and None not in costs else None,
    }


async def main(args):
    if args.trials < 1 or args.requests < 0:
        raise ValueError("重复次数须为正，请求上限须为非负")
    root = args.out
    root.mkdir(parents=True, exist_ok=False, mode=0o700)
    pack = root / "dev.json"
    await replay.capture(pack)
    judges = compare_judges(pack)
    queue = review_queue(pack)
    for row in judges["rows"]:
        row["sample_id"] = queue[row["case"]]["sample_id"]
    with (root / "review.jsonl").open("x", encoding="utf-8") as sheet:
        for item in sorted(queue.values(), key=lambda r: r["sample_id"]):
            sheet.write(json.dumps(item, ensure_ascii=False) + "\n")
    budget = RequestBudget(args.requests, 0, 0)
    with TemporaryDirectory() as tmp:
        build_index(Path(tmp))
        rows = await run_trials(
            Path(tmp), budget, trials=args.trials, controls=args.controls
        )
    summary = summarize(rows)
    report = {
        "schema": "diagnosis-pilot-1",
        "mode": "offline-script",
        "git": revision(),
        "labels": "pending_review",
        "judges": judges,
        "summary": summary,
        "seed": 17,
        "trials": args.trials,
        "request_limit": args.requests,
        "manifests": [manifest_for(c) for c in cases(include_controls=args.controls)],
        "runs": rows,
    }
    with (root / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
    print(json.dumps({"matrices": judges["matrices"], "offline": summary}))
    if summary["completed"] != summary["planned"]:
        return 3
    return 1 if summary["evidence_failures"] else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="必须是新目录")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--requests", type=int, default=160)
    parser.add_argument("--controls", action="store_true")
    try:
        raise SystemExit(asyncio.run(main(parser.parse_args())))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))

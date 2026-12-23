"""Run the frozen benchmark from the repository root with python -m."""

import argparse
import asyncio
import hashlib
import json
import os
import uuid
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from tuagent import ToolResultMessage, TraceRecorder
from tuagent.diagnosis import build_diagnosis_agent, tool_receipts
from tuagent.telemetry.contracts import WindowArgs

from .fixtures import ROOT, Snapshot, build_index, digest, load
from .metrics import compare, summarize
from .pricing import usage_cost, validate_price
from .scorer import score
from .smoke import scripted_model


def json_text(data):
    return json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def configuration(split, price_path):
    protocol = load("protocol_v1.json")
    for name, expected in protocol["assets"].items():
        if digest(name) != expected:
            raise ValueError(f"冻结资产哈希不匹配：{name}")
    prices = read_json(price_path) if price_path else protocol["usd_per_million"]
    identity = json.dumps([protocol, prices], sort_keys=True, ensure_ascii=False)
    fingerprint = hashlib.sha256(identity.encode()).hexdigest()
    tasks = [t for t in load("tasks_v1.json") if split in ("all", t["split"])]
    return protocol, tasks, prices, fingerprint


async def run_suite(tasks, mode, model, trials, fingerprint, price, provider=None):
    run_id = uuid.uuid4().hex
    source = Snapshot()
    rows = []
    with TemporaryDirectory(prefix="tuagent-stage-j-") as temp:
        index = Path(temp)
        build_index(index)
        for task in tasks:
            prompt, table, bounds = (
                task["prompt"],
                task["default_source"],
                task["window"],
            )
            window = WindowArgs(table_name=table, **bounds) if bounds else None
            for trial in range(1, trials + 1):
                current = (
                    scripted_model(prompt, table, bounds)
                    if mode == "offline-smoke"
                    else provider
                )
                agent = build_diagnosis_agent(
                    current,
                    index,
                    window=window,
                    default_source=table,
                    source=source,
                    clock_ms=lambda: source.clock_ms,
                    max_run_seconds=180,
                )
                trace = TraceRecorder()
                source.range_reads.clear()
                result = await agent.run(prompt, on_event=trace)
                receipts = tool_receipts(agent.history)
                messages = [
                    m for m in agent.history if isinstance(m, ToolResultMessage)
                ]
                for receipt, message in zip(receipts, messages, strict=True):
                    receipt["error_code"] = message.error_code
                (run,) = trace.runs()
                usage = (
                    run["usage"]
                    if run["turns"] and all(t["usage"] for t in run["turns"])
                    else None
                )
                execution = (
                    "completed" if result.status == "completed" else "infra_error"
                )
                if result.error_code == "run_timeout":
                    execution = "timeout"
                degradation = [] if usage else ["usage_unknown"]
                if any(
                    isinstance(r["result"], dict) and r["result"].get("fallback_reason")
                    for r in receipts
                ):
                    degradation.append("retrieval_fallback")
                rows.append(
                    {
                        "task_id": task["task_id"],
                        "category": task["category"],
                        "run_id": run_id,
                        "session_id": f"{task['task_id']}-{trial}",
                        "execution": execution,
                        "degradation": degradation,
                        "split": task["split"],
                        "trial": trial,
                        "status": result.status,
                        "error_code": result.error_code,
                        **score(
                            task,
                            result.status,
                            result.text or "",
                            receipts,
                            source.range_reads,
                        ),
                        "turns": len(run["turns"]),
                        "duration_ms": round(run["duration_ms"], 3),
                        **usage_cost(usage, price),
                    }
                )
    return {
        "run_id": run_id,
        "protocol": "diagnosis-v1",
        "fingerprint": fingerprint,
        "mode": mode,
        "model": model,
        "trials": trials,
        "task_ids": [t["task_id"] for t in tasks],
        "summary": summarize(rows),
        "splits": {
            s: summarize([r for r in rows if r["split"] == s])
            for s in sorted({t["split"] for t in tasks})
        },
        "runs": rows,
    }


def markdown(report):
    def display(v):
        return "缺失" if v is None else format(v, ".9g")

    groups = {"全量": report["summary"], **report["splits"]}
    lines = [
        "# 端到端诊断评测",
        "",
        f"{report['mode']} · {report['model']} · 每题 {report['trials']} 次",
        "",
        "| 指标 | " + " | ".join(groups) + " |",
        "|---" * (1 + len(groups)) + "|",
    ]
    for key in report["summary"]:
        lines.append(
            f"| {key} | " + " | ".join(display(v[key]) for v in groups.values()) + " |"
        )
    if "comparison" in report:
        comparison = report["comparison"]
        lines.extend(
            [
                "",
                "## A/B 门禁" + ("通过" if comparison["passed"] else "拦截"),
                "",
                "| 指标 | 基线 | 本次 | 差值 | 退化余量 | 通过 |",
                "|---|---:|---:|---:|---:|---|",
            ]
        )
        for key, row in comparison["metrics"].items():
            values = [
                display(row[k]) for k in ("baseline", "candidate", "delta", "allowance")
            ]
            lines.append(
                "| "
                + " | ".join([key, *values, "是" if row["passed"] else "否"])
                + " |"
            )
    lines.extend(
        [
            "",
            "## 逐题结果",
            "",
            "| 题号 | Trial | 状态 | 失败断言 | Token | USD |",
            "|---|---:|---|---|---:|---:|",
        ]
    )
    for r in report["runs"]:
        failed = ", ".join(k for k, v in r["checks"].items() if not v)
        lines.append(
            f"| {r['task_id']} | {r['trial']} | {r['status']} | {failed or '—'} | "
            f"{display(r['total_tokens'])} | {display(r['estimated_cost_usd'])} |"
        )
    return "\n".join(lines) + "\n"


async def execute(args):
    protocol, tasks, prices, fingerprint = configuration(args.split, args.pricing)
    offline = args.mode == "offline-smoke"
    model = "offline-script" if offline else args.model
    trials = args.trials or (1 if offline else 3)
    price = validate_price(prices, model)
    baseline_path = args.compare
    if not baseline_path and offline and args.split == "all" and trials == 1:
        baseline_path = ROOT / "baseline_offline.json"
    output = args.out or Path("build/diagnosis_eval") / f"{args.mode}.json"
    if output.suffix.lower() != ".json":
        raise ValueError("--out 需要 .json 文件路径")
    if baseline_path and baseline_path.resolve() == output.resolve():
        raise ValueError("基线与候选报告需要使用不同路径")
    baseline = read_json(baseline_path) if baseline_path else None
    # Reject incompatible baselines before opening a paid provider.
    identity = dict(
        fingerprint=fingerprint,
        mode=args.mode,
        trials=trials,
        task_ids=[t["task_id"] for t in tasks],
    )
    if baseline is not None and any(baseline[k] != v for k, v in identity.items()):
        raise ValueError("基线的协议、模式、试验次数或题集不一致")
    async with AsyncExitStack() as stack:
        provider = None
        if not offline:
            from openai import AsyncOpenAI
            from tuagent.providers.chat_completions import ChatCompletionsProvider

            endpoint = os.environ.get("TUAGENT_BASE_URL")
            key = os.environ.get("TUAGENT_API_KEY")
            if not key or not endpoint:
                raise ValueError("live 需要 TUAGENT_API_KEY 和 TUAGENT_BASE_URL")
            client = await stack.enter_async_context(
                AsyncOpenAI(api_key=key, base_url=endpoint, timeout=90, max_retries=0)
            )
            provider = ChatCompletionsProvider(model, client=client, include_usage=True)
        report = await run_suite(
            tasks, args.mode, model, trials, fingerprint, price, provider
        )
    if baseline is not None:
        report["comparison"] = compare(report, baseline, protocol["gates"])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json_text(report), encoding="utf-8")
    output.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
    print(
        f"{args.mode} pass@1={report['summary']['pass@1']:.1%} "
        f"pass^{trials}={report['summary']['pass^k']:.1%}  {output}  {output.with_suffix('.md')}"
    )
    return int(
        not any(r["status"] == "completed" for r in report["runs"])
        or not report.get("comparison", {"passed": True})["passed"]
        or (offline and report["summary"]["pass_rate"] < 1)
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("offline-smoke", "live"))
    parser.add_argument("--model")
    parser.add_argument("--trials", type=int)
    parser.add_argument("--split", choices=("all", "dev", "holdout"), default="all")
    parser.add_argument(
        "--pricing",
        type=Path,
        help="USD per million input/output tokens, JSON by model",
    )
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if args.trials is not None and args.trials < 1:
        parser.error("--trials 必须为正整数")
    if args.mode == "live" and not args.model:
        parser.error("live 需要 --model")
    try:
        return asyncio.run(execute(args))
    except (ValueError, OSError, KeyError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())

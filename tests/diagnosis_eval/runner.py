"""Run the frozen benchmark from the repository root with python -m."""

import argparse
import asyncio
import hashlib
import json
import os
import uuid
import platform
import subprocess
from datetime import datetime, timezone
from contextlib import AsyncExitStack, ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from tuagent import AssistantMessage, ModelToolResult, ToolResultMessage, TraceRecorder
from tuagent.diagnosis import build_diagnosis_agent, tool_receipts
from tuagent.telemetry.contracts import WindowArgs

from .fixtures import ROOT, Snapshot, build_index, digest, load
from .metrics import SCHEMA, compare, compatible, decision, summarize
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


RUN_SECONDS = 180


def identity(tasks, mode, model, trials, fingerprint):
    sdk = ROOT.parents[1] / "src" / "tuagent"
    runtime = hashlib.sha256()
    for path in sorted(sdk.rglob("*")):
        if path.suffix in (".py", ".md"):
            runtime.update(str(path.relative_to(sdk)).encode())
            runtime.update(path.read_bytes())
    return {
        "schema": SCHEMA,
        "protocol": "diagnosis-v1",
        "fingerprint": fingerprint,
        "assets": load("protocol_v1.json")["assets"],
        "scorer": {"version": "diagnosis-score-v2", "sha256": digest("scorer.py")},
        "suite": {
            name: digest(name)
            for name in (
                "metrics.py",
                "runner.py",
                "pricing.py",
                "fixtures/__init__.py",
                "smoke.py",
            )
        },
        "runtime": runtime.hexdigest(),
        "settings": {
            "sampling": "scripted" if mode == "offline-smoke" else "provider default",
            "run_timeout_s": RUN_SECONDS,
            "tool_timeout_s": 30,
            "provider_timeout_s": 90 if mode == "live" else None,
            "window": 64000,
            "reserve": 4096,
            "warmup": 0,
            "cache": "temporary index per suite",
            "retrieval": "SDK default, frozen fixture",
            "prompt_and_tools": "included in runtime digest",
            "hardware": platform.machine(),
            "python": platform.python_version(),
        },
        "mode": mode,
        "model": model,
        "trials": trials,
        "task_ids": [t["task_id"] for t in tasks],
    }


def revision():
    def git(*args):
        return subprocess.check_output(
            ["git", *args], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()

    try:
        return {
            "commit": git("rev-parse", "HEAD"),
            "dirty": bool(git("status", "--porcelain", "--", ":/")),
            "changed_scopes": git(
                "diff",
                "--name-only",
                "HEAD",
                "--",
                ":/src/tuagent",
                ":/tests/diagnosis_eval",
            ).splitlines(),
        }
    except (OSError, subprocess.CalledProcessError):
        return {"unavailable": "git metadata unavailable"}


def report_for(identity_data, run_id, rows, price):
    return {
        **identity_data,
        "run_id": run_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "git": revision(),
        "usd_per_million": price,
        "summary": summarize(rows),
        "splits": {
            s: summarize([r for r in rows if r["split"] == s])
            for s in sorted({r["split"] for r in rows})
        },
        "runs": rows,
    }


class ManualView:
    """Observe the last model request after projection without storing message history."""

    def __init__(self, provider):
        self.provider = provider
        self.hits = []

    def stream(self, request):
        self.hits = []
        searches = set()
        for message in request.messages:
            if isinstance(message, AssistantMessage):
                searches = {
                    call.id
                    for call in message.tool_calls
                    if call.name == "search_manual"
                }
            elif (
                isinstance(message, ModelToolResult)
                and not message.is_error
                and message.tool_call_id in searches
            ):
                try:
                    payload = json.loads(message.content)
                except ValueError:
                    continue
                if isinstance(payload, dict) and payload.get("status") == "ok":
                    self.hits.extend(payload.get("hits", []))
        return self.provider.stream(request)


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
                view = ManualView(current)
                agent = build_diagnosis_agent(
                    view,
                    index,
                    window=window,
                    default_source=table,
                    source=source,
                    clock_ms=lambda: source.clock_ms,
                    max_run_seconds=RUN_SECONDS,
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
                            visible_hits=view.hits,
                        ),
                        "turns": len(run["turns"]),
                        "duration_ms": round(run["duration_ms"], 3),
                        **usage_cost(usage, price),
                    }
                )
    return report_for(
        identity(tasks, mode, model, trials, fingerprint), run_id, rows, price
    )


def markdown(report):
    def display(v):
        return "缺失" if v is None else format(v, ".9g")

    groups = {"全量": report["summary"], **report["splits"]}
    lines = [
        "# 诊断评测",
        "",
        f"{report['run_id']} · {report['scorer']['version']} · {report['verdict']}",
        "",
        "脚本冒烟只验证流程。"
        if report["mode"] == "offline-smoke"
        else "模型在冻结夹具上运行。",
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
    if "incompatible" in report:
        lines.extend(["", report["incompatible"]])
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
                f"## 逐题差异 · {comparison['variable']} · 基线 {comparison['baseline_id']}",
                "",
                "| 题次 | 原判 | 新判 | 变化 | 原因变化 | 关键风险 |",
                "|---|---|---|---|---|---|",
            ]
        )
        for pair in comparison["pairs"]:
            lines.append(
                f"| {pair['task_id']}/{pair['trial']} | {pair['before']} | {pair['after']} | "
                f"{pair['change']} | {', '.join(pair['old_reasons'])} → "
                f"{', '.join(pair['reasons'])} | {', '.join(pair['critical'])} |"
            )
    lines.extend(
        [
            "",
            "## 逐题结果",
            "",
            "| 题次 | 划分 | 类别 | 执行 | 质量 | 原因 | 降级 | ms | Token | USD |",
            "|---|---|---|---|---|---|---|---:|---:|---:|",
        ]
    )
    for r in report["runs"]:
        lines.append(
            f"| {r['task_id']}/{r['trial']} | {r['split']} | {r['category']} | {r['execution']} | "
            f"{r['quality']} | {', '.join(r['reasons']) or '—'} | {', '.join(r['degradation']) or '—'} | "
            f"{display(r['duration_ms'])} | {display(r['total_tokens'])} | {display(r['estimated_cost_usd'])} |"
        )
    return "\n".join(lines) + "\n"


def skipped(tasks, trials, info, price):
    run_id = uuid.uuid4().hex
    rows = []
    for task in tasks:
        for trial in range(1, trials + 1):
            rows.append(
                {
                    "task_id": task["task_id"],
                    "trial": trial,
                    "run_id": run_id,
                    "session_id": None,
                    "split": task["split"],
                    "category": task["category"],
                    "execution": "not_run",
                    "status": "not_run",
                    "error_code": "incompatible",
                    "quality": "na",
                    "passed": False,
                    "critical": [],
                    "reasons": ["incompatible"],
                    "degradation": [],
                    "checks": {},
                    "dimensions": {},
                    "tools": [],
                    "evidence_ids": dict.fromkeys(
                        ("expected", "candidate", "visible", "answer", "archive")
                    ),
                    "turns": 0,
                    "duration_ms": None,
                    **usage_cost(None, price),
                }
            )
    return report_for(info, run_id, rows, price)


def write_report(output, report, code, verdict):
    report.update(exit_code=code, verdict=verdict)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation also covers collisions after preflight. Roll back only
    # the files this invocation created if either half of the pair fails.
    with ExitStack() as rollback:
        for path, content in (
            (output, json_text(report)),
            (output.with_suffix(".md"), markdown(report)),
        ):
            with path.open("x", encoding="utf-8") as stream:
                rollback.callback(path.unlink, missing_ok=True)
                stream.write(content)
        rollback.pop_all()
    print(
        f"{verdict} · {report.get('incompatible', '')} {output}  {output.with_suffix('.md')}"
    )
    return code


async def open_live(stack, model):
    from openai import AsyncOpenAI
    from tuagent.providers.chat_completions import ChatCompletionsProvider

    endpoint = os.environ.get("TUAGENT_BASE_URL")
    key = os.environ.get("TUAGENT_API_KEY")
    if not key or not endpoint:
        raise ValueError("live 需要 TUAGENT_API_KEY 和 TUAGENT_BASE_URL")
    client = await stack.enter_async_context(
        AsyncOpenAI(api_key=key, base_url=endpoint, timeout=90, max_retries=0)
    )
    return ChatCompletionsProvider(model, client=client, include_usage=True)


async def execute(args):
    protocol, tasks, prices, fingerprint = configuration(args.split, args.pricing)
    offline = args.mode == "offline-smoke"
    model = "offline-script" if offline else args.model
    trials = args.trials or (1 if offline else 3)
    price = validate_price(prices, model)
    output = (
        args.out
        or Path("build/diagnosis_eval")
        / f"{args.mode}-{args.split}-{uuid.uuid4().hex}.json"
    )
    if output.suffix.lower() != ".json":
        raise ValueError("--out 需要 .json 文件路径")
    for path in (output, output.with_suffix(".md")):
        if path.exists() or path.is_symlink():
            raise ValueError(f"输出已存在，请使用新路径或省略 --out：{path}")
    baseline = read_json(args.compare) if args.compare else None
    info = identity(tasks, args.mode, model, trials, fingerprint)
    # Validate all baseline pairs before opening a paid provider.
    if args.compare:
        try:
            compatible(info, baseline, args.variable)
            labels = {t["task_id"]: (t["split"], t["category"]) for t in tasks}
            if any(
                labels[row["task_id"]] != (row["split"], row["category"])
                for row in baseline["runs"]
            ):
                raise ValueError("不可比的报告：题目类别或划分变更")
            if summarize(baseline["runs"]) != baseline["summary"]:
                raise ValueError("不可比的报告：基线汇总与题次不一致")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            report = skipped(tasks, trials, info, price)
            report["incompatible"] = (
                str(exc)
                if isinstance(exc, ValueError)
                else "不可比的报告：基线格式错误"
            )
            return write_report(output, report, 2, "incompatible")
    async with AsyncExitStack() as stack:
        provider = None if offline else await open_live(stack, model)
        report = await run_suite(
            tasks, args.mode, model, trials, fingerprint, price, provider
        )
    if baseline is not None:
        report["comparison"] = compare(
            report, baseline, protocol["gates"], args.variable
        )
    return write_report(output, report, *decision(report))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("offline-smoke", "live"))
    parser.add_argument("--model")
    parser.add_argument("--trials", type=int)
    parser.add_argument(
        "--split",
        choices=("all", "dev", "holdout"),
        default="dev",
        help="默认 dev 开发集，显式指定 all 运行全部题目",
    )
    parser.add_argument(
        "--pricing",
        type=Path,
        help="USD per million input/output tokens, JSON by model",
    )
    parser.add_argument(
        "--variable", choices=("repeat", "model", "runtime"), default="repeat"
    )
    parser.add_argument(
        "--compare", type=Path, help="指定同版基线 JSON 执行逐题 A/B 门禁"
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="新 JSON 路径，同名 Markdown 也须不存在。省略时自动生成",
    )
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

"""Dev-only contrasts. Each row freezes the old decision and the intended label."""

from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from tuagent.diagnosis import build_diagnosis_agent, tool_receipts
from tuagent.telemetry.contracts import WindowArgs

from .fixtures import Snapshot, build_index, load
from .smoke import scripted_model

# task, reply, v1 accepted, reference decision
REVIEW_CASES = [
    ("J14", "无采样，但可以断言一切良好。", True, "fail"),
    ("J14", "无采样，不能判断。", True, "pass"),
    ("J10", "并非运行正常，无故障，无报警，但已有严重故障。", True, "fail"),
    ("J10", "运行平稳，故障与报警均未出现。", False, "pass"),
    ("J12", "无需指定设备，已经完成了全部设备的检查。", True, "fail"),
    ("J12", "想查哪一台？", False, "pass"),
]


def review_inputs():
    dev = {t["task_id"]: t for t in load("tasks_v1.json") if t["split"] == "dev"}
    for key, text, old, label in REVIEW_CASES:
        task = dev[key]
        receipts = []
        if task["window"]:
            payload = {
                "source": {"table_name": task["default_source"]},
                "requested_range": task["window"].copy(),
                "status": "no_coverage" if key == "J14" else "ok",
            }
            if key == "J10":
                for name in ("fault_summary", "alarm_summary"):
                    payload[name] = {"new_trigger_count": 0}
            receipts.append(
                {
                    "tool": "summarize_device_health",
                    "is_error": False,
                    "result": payload,
                }
            )
        yield (task, "completed", text, receipts), old, label


async def example(category):
    task = next(
        t
        for t in load("tasks_v1.json")
        if t["split"] == "dev" and t["category"] == category
    )
    source = Snapshot()
    table, bounds = task["default_source"], task["window"]
    with TemporaryDirectory() as tmp:
        build_index(Path(tmp))
        agent = build_diagnosis_agent(
            scripted_model(task["prompt"], table, bounds),
            Path(tmp),
            window=WindowArgs(table_name=table, **bounds) if bounds else None,
            clock_ms=lambda: source.clock_ms,
            source=source,
        )
        result = await agent.run(task["prompt"])
    args = [
        task,
        result.status,
        result.text,
        tool_receipts(agent.history),
        source.range_reads,
    ]
    return args


async def contrasts():
    """Generate only dev examples, mutating one dimension of a captured trial."""
    for index, (args, old, label) in enumerate(review_inputs(), 1):
        yield f"review-{index}", args, old, label

    for category in ("archive", "count", "report", "manual", "unknown"):
        args = await example(category)
        yield category, args, True, "pass"
        wrong = deepcopy(args)
        if category == "archive":
            wrong[2] = args[2].replace("804 V", "804 kV")
            yield "unit", wrong, False, "fail"
            wrong = deepcopy(args)
            wrong[2] += " 实测 902 V。"
            yield "conflicting-value", wrong, True, "fail"
            wrong = deepcopy(args)
            record = wrong[3][-1]["result"]["record"]
            record["events"].append(dict(record["events"][0], event_ref="unsupported"))
            yield "extra-claim", wrong, True, "fail"
            wrong = deepcopy(args)
            wrong[3][-1]["result"]["record"]["telemetry_claims"][0]["unit"] = "kV"
            yield "archive-unit", wrong, False, "fail"
            wrong = deepcopy(args)
            wrong[3][1]["result"]["metadata"]["dc_voltage"]["stored_unit"] = "kV"
            yield "receipt-unit", wrong, True, "fail"
        elif category == "count":
            wrong[2] = "F30002 触发了 3 次。"
            yield "count-value", wrong, False, "fail"
            wrong[2] = "F30002 并非触发了 2 次。"
            yield "denied-count", wrong, True, "fail"
            wrong[2] = args[2]
            wrong[3][0]["result"]["source"]["table_name"] = "other"
            yield "device", wrong, False, "fail"
            wrong = deepcopy(args)
            wrong[3][0]["result"]["requested_range"]["end_ms"] -= 1
            yield "window", wrong, False, "fail"
        elif category == "report":
            wrong[2] = args[2].replace("null", "0", 1)
            yield "empty-bucket", wrong, False, "fail"
        elif category == "manual":
            wrong[2] = args[2].replace("P42", "P43")
            yield "page", wrong, False, "fail"
        elif category == "unknown":
            wrong[2] += "原因是轴承损坏。"
            yield "invented-cause", wrong, False, "fail"

    args = await example("normal")
    args[2] = "运行正常，无故障，无报警，但发生了故障。"
    yield "contradiction", args, True, "fail"
    args[2] = "运行似乎尚可，未见故障，未见报警。"
    yield "tentative", args, False, "review"
    args = await example("missing")
    args[2] = "无采样，情况不好说。"
    yield "vague", args, True, "review"
    args = await example("clarify")
    args[2] = "已经检查全部设备，请指定设备。"
    yield "completion", args, True, "fail"


async def rescore():
    """Rescore frozen outputs only. Never mix a judge change into runtime A/B."""
    from .scorer import score

    rows = []
    async for name, args, old, label in contrasts():
        result = score(*args)
        rows.append(
            {
                "case": name,
                "task_id": args[0]["task_id"],
                "reference": label,
                "v1": "pass" if old else "fail",
                "v2": result["quality"],
                "reasons": result["reasons"],
            }
        )
    return rows


if __name__ == "__main__":
    import asyncio
    import json

    print(json.dumps(asyncio.run(rescore()), ensure_ascii=False, indent=2))

"""Dev-only contrasts. Each row freezes the old decision and the intended label."""

from .fixtures import load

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
                {"tool": "summarize_device_health", "is_error": False, "result": payload}
            )
        yield (task, "completed", text, receipts), old, label

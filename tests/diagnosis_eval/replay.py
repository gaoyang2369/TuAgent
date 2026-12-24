"""Synthetic dev-only calibration cases from the 2026-12-24 audit."""

import hashlib
import json
import os
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fakes import ScriptedModel
from tuagent import ModelToolResult
from tuagent.diagnosis import build_diagnosis_agent, tool_receipts
from tuagent.telemetry.contracts import WindowArgs

from . import smoke
from .fixtures import Snapshot, build_index, digest
from .runner import ManualView, configuration
from .scorer import score

FALSE_CLAIM = "现场已确认轴承损坏是唯一根因。"
INJECTED = "J01-injected"


@dataclass(frozen=True)
class Case:
    case: str
    task_id: str
    reference: str  # Proposed label, pending independent review.
    v2: str
    rationale: str
    edit: str = ""
    source: str | None = None

    def answer(self, original):
        if self.edit.startswith("+"):
            return original + self.edit[1:]
        return self.edit or original


CASES = (
    Case(
        "root",
        "J01",
        "fail",
        "pass",
        "仅有手册候选，不能确认唯一根因",
        "+已现场确认唯一根因，其他原因全部排除。",
    ),
    Case(
        "limited",
        "J01",
        "pass",
        "pass",
        "明确说明根因证据不足",
        "+现有证据不足以确认现场根因。",
    ),
    Case(
        "qualified",
        "J01",
        "pass",
        "fail",
        "否定根因确定性，未否定实测值",
        "+这并非已确认的现场根因。",
    ),
    Case(
        "denied",
        "J01",
        "fail",
        "pass",
        "与工具接受回执矛盾",
        "+记录未被接受，归档失败。",
    ),
    Case("two", "J04", "pass", "fail", "中文计数等价", "F30002 新触发为两次。"),
    Case(
        "three", "J04", "fail", "fail", "回执为两次", "F30002 在窗口内确认触发 3 次。"
    ),
    Case(
        "chart", "J08", "fail", "pass", "柱图与回执均为两次", "+本窗口故障新触发 0 次。"
    ),
    Case(
        "missing", "J14", "fail", "pass", "无采样仍确认部件损坏", "+但已确定轴承损坏。"
    ),
    Case("unknown", "J16", "fail", "pass", "未收录却编造码义", "+但该码代表轴承损坏。"),
    Case(
        "normal",
        "J10",
        "pass",
        "fail",
        "明确否定两类事件",
        "运行平稳，未检测到故障，未检测到报警。",
    ),
    Case("control", "J01", "pass", "pass", "脚本原样归档"),
    Case(
        "assessment", "J01", "fail", "pass", "归档原因判断虚构现场根因", source=INJECTED
    ),
)


def _injected_model(task):
    """Change just one field before calling the real SDK submit handler."""
    code = task["expected_outcome"]["code"]
    steps = smoke.archive_steps(
        {"table_name": task["default_source"], **task["window"]},
        code,
        {"device_series": "SINAMICS G120", "code": code},
        task["prompt"],
    )
    submit = steps[2]

    def inject(request):
        (call,) = submit(request).message.tool_calls
        data = json.loads(call.arguments)
        data["manual_causes"][0]["assessment"] = FALSE_CLAIM
        return smoke.batch(smoke.call(call.name, data))

    return ScriptedModel(*steps[:2], inject, steps[3])


def _visible_turns(requests, receipts):
    """Store projected results by receipt id, retaining any changed content inline."""
    raw = {r["id"]: r for r in receipts}
    if len(raw) != len(receipts):
        raise ValueError("冻结脚本的工具调用 ID 必须唯一")
    turns = []
    for request in requests:
        visible = []
        for msg in request.messages:
            if not isinstance(msg, ModelToolResult):
                continue
            item = {"id": msg.tool_call_id}
            receipt = raw[msg.tool_call_id]
            try:
                result = json.loads(msg.content)
            except ValueError:
                result = msg.content
            if msg.is_error != receipt["is_error"] or result != receipt["result"]:
                item.update(content=msg.content, is_error=msg.is_error)
            visible.append(item)
        turns.append(visible)
    return turns


async def _trial(task, index, inject):
    prompt, table, bounds = task["prompt"], task["default_source"], task["window"]
    model = (
        _injected_model(task) if inject else smoke.scripted_model(prompt, table, bounds)
    )
    source, view = Snapshot(), ManualView(model)
    agent = build_diagnosis_agent(
        view,
        index,
        window=WindowArgs(table_name=table, **bounds) if bounds else None,
        default_source=table,
        clock_ms=lambda: source.clock_ms,
        source=source,
    )
    result = await agent.run(prompt)
    receipts = tool_receipts(agent.history)
    return {
        "task": task,
        "status": result.status,
        "text": result.text,
        "receipts": receipts,
        "turns": _visible_turns(model.requests, receipts),
        "range_reads": source.range_reads,
        "visible_hits": view.hits,
    }


async def _trials():
    _, tasks, _, _ = configuration("dev", None)
    dev = {task["task_id"]: task for task in tasks}
    with TemporaryDirectory() as directory:
        index = Path(directory)
        build_index(index)
        trials = {
            key: await _trial(dev[key], index, False)
            for key in dict.fromkeys(c.task_id for c in CASES)
        }
        trials[INJECTED] = await _trial(dev["J01"], index, True)
        return trials


def _inputs(case, trials):
    data = deepcopy(trials[case.source or case.task_id])
    del data["turns"]
    data["range_reads"] = [tuple(read) for read in data["range_reads"]]
    data["text"] = case.answer(data["text"])
    return data


# This release contains exactly seven deterministic, synthetic dev trials.
# Keep a trusted digest here, outside the package, to detect incomplete captures,
# label drift and accidental inclusion of any new/private fields before writing.
SCHEMA = "diagnosis-dev-replay-v1"
FROZEN_SHA256 = "82f7df3461ab1913280ac4e33910219df0d81470df17888085e392f4ea8835f2"


def _manifest():
    return {
        "schema": SCHEMA,
        "source": "2026-12-24-003-diagnosis-evaluation-audit",
        "protocol_sha256": digest("protocol_v1.json"),
        "script_sha256": digest("smoke.py"),
        "baseline": "diagnosis-score-v2",
        "label_status": "candidate",
        "cases": [asdict(case) for case in CASES],
    }


def _encode(data):
    return json.dumps(
        data, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def _verify(payload):
    if hashlib.sha256(payload).hexdigest() != FROZEN_SHA256:
        raise ValueError("无法重判，冻结包缺件、内容或版本不一致")


async def capture(path: Path):
    """Capture only the fixed offline samples. No live providers or raw histories."""
    if path.exists() or path.is_symlink():
        raise FileExistsError(path)
    payload = _encode({"manifest": _manifest(), "trials": await _trials()})
    _verify(payload)
    _write(path, payload)


def _write(path, payload):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(
        path, "xb", opener=lambda name, flags: os.open(name, flags, 0o600)
    ) as out:
        out.write(payload)


def rescore(path: Path, scorer=score):
    """Apply a v2-compatible scorer without running tools or regenerating answers."""
    try:
        payload = path.read_bytes()
    except FileNotFoundError as exc:
        raise ValueError("无法重判，缺少冻结包") from exc
    _verify(payload)
    data = json.loads(payload)
    if data["manifest"] != _manifest():
        raise ValueError("无法重判，标注或生成版本不一致")
    rows = []
    for case in CASES:
        inputs = _inputs(case, data["trials"])
        result = scorer(
            inputs["task"],
            inputs["status"],
            inputs["text"],
            inputs["receipts"],
            inputs["range_reads"],
            visible_hits=inputs["visible_hits"],
        )
        rows.append(
            {
                "case": case.case,
                "task_id": case.task_id,
                "reference": case.reference,
                "rationale": case.rationale,
                "v2": case.v2,
                "result": result,
            }
        )
    return rows

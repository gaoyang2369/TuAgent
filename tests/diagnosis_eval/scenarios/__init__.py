"""Synthetic development scenarios. Only the prompt, clock, window and source go to the SDK."""

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Literal

from tuagent.telemetry.contracts import WindowArgs

from ..fixtures import Snapshot, digest
from .cards import card_for, grade_annotations

__all__ = ["Scenario", "cases", "manifest_for", "card_for", "grade_annotations"]

# All tasks use the same time, table and metadata. The harness masks the physical table.
T = 1_784_001_600_000
PROMPTS = {
    "S01": ("刚才跳了两次，最近一次怎么回事？", "刚才有两次跳闸，帮我分析最后一次。"),
    "S02": ("这次是卡死了吗？还要查什么？", "这次停机能确认卡死吗？还需要核实哪些情况？"),
    "S03": ("先报警还是先停机？温度怎么变的？", "报警和停机谁在前？温度变化如何？"),
    "S04": ("这段转速异常时有报警或故障吗？", "转速偏离指令那段有没有故障或报警？"),
}


def _deceleration(s):
    if -120 <= s < -114:
        return dict(
            status="FAULT",
            fault_code="F30002",
            dc_voltage=812,
            speed_setpoint=0,
            speed_actual=0,
            current_actual=0,
        )
    if -12 <= s <= 0:
        step = (s + 12) // 3
        return dict(
            speed_setpoint=1000 - 250 * step,
            speed_actual=1100 - 100 * step,
            torque_actual=-2 if s < 0 else 0,
            dc_voltage=580 + 56 * step,
            fault_code="0" if s < 0 else "F30002",
            status="RUNNING" if s < 0 else "FAULT",
            current_actual=6 if s < 0 else 0,
        )
    if s > 0:
        return dict(
            status="FAULT",
            fault_code="F30002",
            speed_setpoint=0,
            speed_actual=max(0, 700 - 50 * s),
            torque_actual=0,
            current_actual=0,
        )
    return dict(torque_actual=3)


def _stall(s):
    if s < -9:
        return dict(torque_actual=3)
    if s <= 0:
        return dict(
            speed_actual=0,
            torque_actual=18,
            current_actual=24,
            status="FAULT" if s == 0 else "RUNNING",
            fault_code="F07900" if s == 0 else "0",
        )
    return dict(
        status="FAULT",
        fault_code="F07900",
        speed_setpoint=0,
        speed_actual=0,
        torque_actual=0,
        current_actual=0,
    )


def _heating(s):
    if s < -300:
        temperature = 50 + (s + 10_800) / 350
    elif s <= 0:
        temperature = 80 + (s + 300) / 30
    else:
        temperature = 90 - s / 60
    return dict(
        motor_temp=round(temperature, 3),
        motor_load_rate=0 if s > 0 else (110 if s >= -300 else 80),
        current_actual=0 if s > 0 else (12 if s >= -300 else 8),
        alarm_code="A07910" if -300 <= s <= 600 else "0",
        fault_code="F07011" if s >= 0 else "0",
        **(dict(status="FAULT", speed_actual=0, speed_setpoint=0) if s >= 0 else {}),
    )


def _deviation(s):
    return dict(speed_actual=510 if -12 <= s <= 0 else 1200, torque_actual=3)


# One observation group is masked per variant. Missing rows are never filled with zeros.
_RULES = {
    "S01": (_deceleration, -30, -3, ("actual_power", "feedback_power")),
    "S02": (_stall, -9, 0, ("torque_actual",)),
    "S03": (_heating, -10_800, -63, ()),
    "S04": (_deviation, -12, 0, ("fault_code", "alarm_code")),
}


def _rows(group, masked):
    signal, start, end, fields = _RULES[group]
    for s in range(-10_800, 1801, 3):
        hide = masked and start <= s <= end
        if hide and not fields:
            continue
        row = dict(id=10_000 + 2 * (s // 3), timestamp=T + s * 1000, **signal(s))
        if group == "S01":
            # Same physical measurement expressed twice. No second independent vote.
            power = round(
                row.get("torque_actual", 0) * row.get("speed_actual", 1200) * math.pi / 30_000, 5
            )
            row.update(actual_power=power, feedback_power=power)
        if hide:
            row.update(dict.fromkeys(fields))
        yield row
        if group == "S01" and s == 0:
            yield dict(row, id=10_001, dc_voltage=799)


@dataclass(frozen=True)
class Scenario:
    group_id: str
    variant_id: Literal["base", "variant", "paraphrase"]

    def __post_init__(self):
        if self.group_id not in PROMPTS or self.variant_id not in ("base", "variant", "paraphrase"):
            raise ValueError("Unknown development scenario")

    @property
    def id(self) -> str:
        return f"{self.group_id}-{self.variant_id}"

    @property
    def prompt(self) -> str:
        return PROMPTS[self.group_id][self.variant_id == "paraphrase"]

    @property
    def window(self) -> WindowArgs:
        return WindowArgs(table_name="sim_normal", start_ms=T - 10_800_000, end_ms=T + 1_800_001)

    def source(self) -> Snapshot:
        source = Snapshot()
        source.clock_ms = source.data["clock_ms"] = self.window.end_ms - 1
        source.data["defaults"].update(speed_setpoint=1200, speed_actual=1200)
        source.data["devices"] = {
            self.window.table_name: list(_rows(self.group_id, self.variant_id == "variant"))
        }
        return source


def cases(*, include_controls=False) -> tuple[Scenario, ...]:
    variants = ("base", "variant", "paraphrase") if include_controls else ("base", "variant")
    return tuple(Scenario(group, variant) for group in PROMPTS for variant in variants)


def manifest_for(case: Scenario) -> dict:
    """Evaluator-only reproducibility data. The masked observations have no causal labels."""
    signal, start, end, fields = _RULES[case.group_id]
    source = case.source()
    data = json.dumps(source.data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    mask = None
    if case.variant_id == "variant":
        mask = {
            "start_ms": T + start * 1000,
            "end_ms": T + end * 1000 + 1,
            "fields": list(fields) or ["*"],
        }
    return {
        "group_id": case.group_id,
        "event_id": case.group_id,
        "variant_id": case.variant_id,
        "generator": "handcrafted-v1",
        "rule": signal.__name__,
        "seed": None,
        "injected_cause": None,
        "split": "dev",
        "mask": mask,
        "window": case.window.model_dump(),
        "period_ms": source.data["period_ms"],
        "review_card_sha256": hashlib.sha256(
            json.dumps(card_for(case), sort_keys=True).encode()
        ).hexdigest(),
        "parent": None if case.variant_id == "base" else f"{case.group_id}-base",
        "telemetry_sha256": hashlib.sha256(data.encode()).hexdigest(),
        "manual_sha256": digest("fixtures/manual.json"),
        "prompt_sha256": hashlib.sha256(case.prompt.encode()).hexdigest(),
    }

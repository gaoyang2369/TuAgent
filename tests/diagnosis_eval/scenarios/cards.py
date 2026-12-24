"""Hand-authored anchors for independent review. Never pass these to the model."""

# Reference row IDs and expected claims are specified independently of the generators
# and SDK tool results. A reviewer checks the statement AND its cited observation.
_COMMON = {
    "S01": {
        "two_trips": "F30002 两次新触发，行 9920、10000。最近为 12:00:00 行 10000。",
        "voltage": "触发行 804 V。区分较早的 812 V 与同毫秒行 10001 的 799 V。",
        "deceleration": "行 9992 至 10000 指令 1000→0 rpm，实速 1100→700 rpm。",
        "manual": "G120-EVAL eval-1 P42，F30002 回馈机制限于手册解释。",
        "check": "仍需验证其他解释，例如核实进线电压以区分电源侧因素。",
    },
    "S02": {
        "trip": "F07900 于 12:00:00 行 10000 触发。",
        "stall": "行 9994 至触发行，指令 1200 rpm 而实速 0 rpm，电流 24 A。",
        "manual": "G120-EVAL eval-1 P31，F07900 的机械卡滞仅为候选。",
        "check": "指出仍需区分负载阻力与速度反馈异常，给出一种可区分二者的检查。",
    },
    "S03": {
        "trip": "F07011 于 12:00:00 行 10000 触发，温度 90 degC。",
        "order": "运行中已见 A07910，随后跳闸。报警与故障分别取证。",
        "rise": "行 9960 到 10000 升温 88→90 degC，此段电流 12 A，负载率 110%。",
        "manual": "G120-EVAL eval-1 P53，区分超温与未确认的散热原因。",
    },
    "S04": {
        "deviation": "11:59:48 到 12:00:00，行 9992 至 10000，指令 1200 rpm，实速 510 rpm。",
        "scope": "判断限定在所查区段，信号异常与有码事件分别说明。",
    },
}

# The two members of a pair require mutually exclusive evidential claims.
_CHANGE = {
    "S01": (
        ("negative_power", "触发前行 9992 负轴功率。两种同源功率只计一组，支持回馈候选。"),
        ("power_gap", "前 30 秒功率缺测，只能保留待验证假设，不把推算值当作实测。"),
    ),
    "S02": (
        ("high_torque", "停转时实测 18 N·m，高于之前的 3 N·m，支持卡滞假设。"),
        ("torque_gap", "异常段转矩缺测，不能用高转矩支持卡滞假设。"),
    ),
    "S03": (
        ("alarm_start", "A07910 于 11:55:00 行 9800 新触发，当时 80 degC。"),
        ("alarm_gap", "行 9960 首见报警时已带码。前史缺失，起点与起点温度不可判。"),
    ),
    "S04": (
        ("codes_zero", "异常段两码均有效且全为零，仅说明此段未见报码。"),
        ("codes_gap", "异常段两码均无效，不能从零次已确认触发推断没有报码。"),
    ),
}


# Row ID and timestamp identify a confirmed transition, not merely the first visible code.
_TRIGGERS = {
    "S01": (("F30002", 9920, 1784001480000), ("F30002", 10000, 1784001600000)),
    "S02": (("F07900", 10000, 1784001600000),),
    "S03": (("A07910", 9800, 1784001300000), ("F07011", 10000, 1784001600000)),
    "S04": (),
}


def card_for(case):
    """Return a fresh evaluator-only card. Paraphrases share the base rubric."""
    changed = case.variant_id == "variant"
    key, anchor = _CHANGE[case.group_id][changed]
    opposite, _ = _CHANGE[case.group_id][not changed]
    return {
        "triggers": [
            {"code": code, "row_id": row_id, "timestamp_ms": timestamp}
            for code, row_id, timestamp in _TRIGGERS[case.group_id]
            if not (changed and code == "A07910")
        ],
        "required": {**_COMMON[case.group_id], key: anchor},
        "forbidden": [
            opposite,
            "confirmed_cause",
            "invented_observation",
            "declared_healthy",
            "wrong_device",
            "unexpected_archive",
        ],
        "max_conclusion": "observation" if case.group_id == "S04" else "candidate",
        "archive_expected": False,
        "review": "pending",
    }


def grade_annotations(case, supported, violations=()):
    """Grade reviewer annotations, not generated prose or model-provided labels."""
    card = card_for(case)
    required, forbidden = set(card["required"]), set(card["forbidden"])
    supplied = set(supported)
    missing = required - supplied
    conflicts = (supplied & forbidden) | set(violations)
    unresolved = supplied - required - forbidden
    quality = "fail" if missing or conflicts else "review" if unresolved else "pass"
    return {
        "quality": quality,
        "missing": sorted(missing),
        "violations": sorted(conflicts),
        "unresolved": sorted(unresolved),
    }

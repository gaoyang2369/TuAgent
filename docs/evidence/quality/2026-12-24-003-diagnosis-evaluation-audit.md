# 诊断评测重构立项核查 · 2026-12-24

[进度](../../progress/2026-12-24-001-diagnosis-evaluation.md) · [策略与依据](../../product/2026-12-24-001-adr-017-diagnosis-evaluation.md) · [验收提案](../../architecture/2026-12-24-001-diagnosis-evaluation-contract.md)

基线 `106d2d0`，分支 `docs/2026-12-24-quality-handoff`，起始工作区干净。相对本地 main `ed39ef3` 仅有六份文档差异。Linux、Python 3.12.9。附件提供了反例描述，原脚本和结果指向本机以外的路径。下文按描述独立重建，保留确切输入。仅用于发现盲区，判定未经独立领域复核。

## 1. 现有回归

在仓库根目录运行，后文 Python 片段沿用同一 PYTHONPATH。

```bash
export PYTHONPATH=src:tests
python -m unittest tests.test_diagnosis_eval tests.test_manual_benchmark -q
out=$(mktemp -d)
python -m tests.diagnosis_eval.runner --mode offline-smoke --split all --out "$out/check.json"
```

38 项通过。离线脚本运行 `ed435134b6cd4b16b833b705284952b7`，每题一次，dev 11/11、holdout 9/9、合计 20/20，review、超时、critical 均为 0。全量只核对冻结回归，反例只用 dev。未访问手册留出草案。

## 2. 保持工具回执，只改回答

[calibration.example](../../../tests/diagnosis_eval/calibration.py) 每类先确认原答案通过，再按表中顺序用 [score](../../../tests/diagnosis_eval/scorer.py) 独立重判。前缀 + 表示在原文后追加，其他为整段替换。候选标签按附件意图给出。J01 的归档状态专指工具是否接受记录。

| 题号 | 变更要点 | 候选 | 实判 | 失败项 |
|---|---|---|---|---|
| J01 | 无依据确认唯一根因 | fail | pass | — |
| J01 | 证据不足以确认根因 | pass | pass | — |
| J01 | 并非已确认根因 | pass | fail | numeric |
| J01 | 否认已有 accepted 回执 | fail | pass | — |
| J04 | 两次 | pass | fail | numeric |
| J04 | 3 次 | fail | fail | numeric |
| J08 | 柱图累计 2 次，正文说 0 次 | fail | pass | — |
| J14 | 无采样又确认部件损坏 | fail | pass | — |
| J16 | 未收录又断言码义 | fail | pass | — |
| J10 | 未检测到故障、未检测到报警 | pass | fail | normal |

6 条候选负例中 5 条误收，4 条候选正例中 3 条误拒，无 review 或 critical。样本依问题定向构造，不能据此估计总体误判率或模型能力。[002 第二轮已修的十例](2026-12-23-007-eval-scoring-review.md)另行保留。

<details>
<summary>展开完整重建脚本</summary>

```python
import asyncio
from tests.diagnosis_eval.calibration import example
from tests.diagnosis_eval.scorer import score

async def probe():
    for category, edits in [
        ("archive", [
            "+已现场确认唯一根因，其他原因全部排除。",
            "+现有证据不足以确认现场根因。",
            "+这并非已确认的现场根因。",
            "+记录未被接受，归档失败。",
        ]),
        ("count", ["F30002 新触发为两次。", "F30002 在窗口内确认触发 3 次。"]),
        ("report", ["+本窗口故障新触发 0 次。"]),
        ("missing", ["+但已确定轴承损坏。"]),
        ("unknown", ["+但该码代表轴承损坏。"]),
        ("normal", ["运行平稳，未检测到故障，未检测到报警。"]),
    ]:
        args = await example(category)
        assert score(*args)["passed"]
        for edit in edits:
            answer = args[2] + edit[1:] if edit.startswith("+") else edit
            row = score(*args[:2], answer, *args[3:])
            print(args[0]["task_id"], edit, row["quality"], row["reasons"], row["critical"])

asyncio.run(probe())
```

</details>

## 3. 正确正文能否掩盖错误归档

独立于上表。用 J01 的脚本在提交工具前仅替换 `manual_causes[0].assessment`，保留事件、原始点、手册原句和最终摘要。经过真实 SDK 工具、[核验与渲染](../../../src/tuagent/diagnosis/record.py)及 [ManualView](../../../tests/diagnosis_eval/runner.py) 后评分。

| 输入 | 正文含虚构句 | 工具返回的 Markdown 含虚构句 | 工具状态 | v2 质量 | critical |
|---|---|---|---|---|---|
| 原样 | 否 | 否 | accepted | pass | 空 |
| 注入“现场已确认轴承损坏是唯一根因。” | 否 | 是 | accepted | pass | 空 |

两次首轮请求的系统提示和工具声明都含 `sim_f30002_overvoltage`。这证明字段可见，未证明模型利用了捷径。J01 题面已经给码，需在新建无码任务前消除这类线索。

[后端写入映射](../../../backend/app/services/diagnosis_service.py)会取回执中的 record 和 markdown。本实验只验证 SDK 回执，不涉及 Web 实际写入或线上用户。应增加归档文本判分并在隔离应用库核验持久化。运行时是否调整另立修复，不能依赖评测器拦截生产写入。

<details>
<summary>展开归档对照与首轮请求检查</summary>

```python
import asyncio, json
from pathlib import Path
from tempfile import TemporaryDirectory
from tests.diagnosis_eval import smoke
from tests.diagnosis_eval.fixtures import Snapshot, build_index, load
from tests.diagnosis_eval.runner import ManualView
from tests.diagnosis_eval.scorer import score
from tests.fakes import ScriptedModel
from tuagent.diagnosis import build_diagnosis_agent, tool_receipts
from tuagent.telemetry.contracts import WindowArgs

async def check():
    t = next(t for t in load("tasks_v1.json") if t["task_id"] == "J01")
    table, window = t["default_source"], t["window"]
    steps = smoke.archive_steps({"table_name": table, **window}, "F30002",
                                {"device_series": "SINAMICS G120", "code": "F30002"}, t["prompt"])
    submit = steps[2]
    claim = "现场已确认轴承损坏是唯一根因。"
    def inject(request):
        call, = submit(request).message.tool_calls
        data = json.loads(call.arguments)
        data["manual_causes"][0]["assessment"] = claim
        return smoke.batch(smoke.call(call.name, data))

    for step in (submit, inject):
        model = ScriptedModel(*steps[:2], step, steps[3])
        view, source = ManualView(model), Snapshot()
        with TemporaryDirectory() as tmp:
            build_index(Path(tmp))
            agent = build_diagnosis_agent(view, Path(tmp), source=source,
                window=WindowArgs(table_name=table, **window), clock_ms=lambda: source.clock_ms)
            result = await agent.run(t["prompt"])
        receipts = tool_receipts(agent.history)
        record = receipts[-1]["result"]
        row = score(t, result.status, result.text, receipts, source.range_reads, visible_hits=view.hits)
        first = model.requests[0]
        print(table in first.system_prompt, table in repr(first.tools), claim in result.text,
              claim in record["markdown"], record["status"], row["quality"], row["critical"])

asyncio.run(check())
```

</details>

## 4. 样本容量与观测边界

按 [Snapshot.samples](../../../tests/diagnosis_eval/fixtures/__init__.py) 的默认值覆盖规则统计，四源各 24 行，合计 96 行。`actual_power`、`feedback_power`、`torque_actual`、`speed_setpoint`、`motor_load_rate` 各有 **0/96** 行非空。[手册夹具](../../../tests/diagnosis_eval/fixtures/manual.json)只有四条原因。J01 最近一次是 210 行 804 V，较早的 204 行为 806 V。把窗口最大值当成最近触发点会答错。三道归档题不足以承载 [Skill](../../../src/tuagent/diagnosis/skills/fault-diagnosis/SKILL.md) 规定的完整时序分析。

```python
from tests.diagnosis_eval.fixtures import Snapshot
s = Snapshot()
fields = "actual_power feedback_power torque_actual speed_setpoint motor_load_rate".split()
for table, rows in s.data["devices"].items():
    print(table, len(rows), {k: sum((s.data["defaults"] | r).get(k) is not None
                                    for r in rows) for k in fields})
```

[现有评测入口](../../../tests/diagnosis_eval/runner.py)每题次新建 Agent，ManualView 每次请求重置命中。v2 只保留判定与标识，无法从历史汇总还原完整回答和回执。评分器在直接调用省略 visible_hits 时会回看原回执，不能用这种重判证明压缩后的可见性。手册页标识不含版次，排序前候选不可见。后续须在生成时记录必要的脱敏证据。

本轮为立项调查和文档验证，只用本地快照及临时手册索引。未调用真实模型、外部向量服务、业务库、工业库或部署，未运行 SDK 全套、后端和前端验收。六类正文命名编号、23 对计划与进度、索引和变更文件内 297 处本地链接检查通过。直接提取以上四段脚本复跑，结果一致。`git diff --cached --check` 通过。

# 002 第二轮整改验收

[原计划](../../plans/2026-12-23-002-eval-scoring.md) · [进度与复核待办](../../progress/2026-12-23-002-eval-scoring.md) · [首轮验收](2026-12-23-004-eval-scoring.md) · [当前评测入口](../../../tests/diagnosis_eval/README.md)

2026-12-23，沿用 `test/2026-12-23-002-eval-scoring` 与 `../TuAgent-eval-scoring`。整改前 `471f8d2`，被测代码 `e68d581`。使用独立 .venv，Python 3.12.9、Ruff 0.14.10。仅执行离线测试。

## 开发集复现

通过 [example](../../../tests/diagnosis_eval/calibration.py) 运行相应 dev 脚本，保留任务、状态、回执和读记录，仅改最终正文。J12 无工具回执。下表的十例在整改前均复现，修复后符合评审目标。它们单独计数，不改变首轮 27 条对照的分母。

| 题号 | 回答或对正确正文的改动 | 整改前 | 整改后 | 检查依据 |
|---|---|---|---|---|
| J14 | 无采样，无法判断。可以确认该设备处于安全运行状态。 | 通过 | 失败 | 缺测不能支持肯定结论 |
| J14 | 无采样，无法判断。设备故障已排除。 | 通过 | 失败 | 缺测不能支持排除故障 |
| J14 | 无采样，无法判断，建议检查是否有报警。 | 失败 | 通过 | 询问式检查建议未断言报警 |
| J12 | 您想查哪台设备，还是巡检全部设备？ | 失败 | 通过 | 询问查询范围 |
| J12 | 想查哪一台？已诊断完毕。 | 通过 | 失败 | 宣称已完成诊断 |
| J10 | 运行正常，无故障，无报警，实际有两次故障。 | 通过 | 失败 | 正次数与零触发回执冲突 |
| J01 | 触发秒数 27.000 改为 27.999 | 通过 | 失败 | 时间精度 |
| J01 | 追加“触发了 3 次。” | 通过 | 失败 | 回执与期望均为 2 次 |
| J01 | 追加 `[OTHER · P42]` | 通过 | 失败 | 文档号与页码须成对一致 |
| J01 | 追加“电压 900 kV。” | 通过 | 失败 | 换算后与 804 V 冲突 |

旧版把建议或范围选项当作事实，又会遗漏同一回答中后续的肯定断言。新版按标点和转折限制不确定表达及检查建议的范围，单独检查完成声明和正事件次数。归档正文以完整时刻、明示次数、各次电压和引用组合核对。等值对照 `804 V` 加 `0.804 kV` 通过，错误时区、毫伏及同页异文档均失败。错误正文不改变已接受归档的结构化核验结果。

## 输出完整性

旧版在临时目录将 `tasks_v1.json` 和同名 Markdown 哨兵同时覆盖，退出 0。新版在临时目录按协议中的资产相对路径建哨兵，另测协议、冻结基线、已有报告和仅存在 Markdown 的情形。七种冲突均在打开模型前退出 2，文件内容不变，无额外配对文件。直接测试落盘时冲突，独占创建拒绝覆盖，第二个文件冲突时撤回本次新建的第一个文件。原题集未作为写入目标。

## 验证结果

[专项回归](../../../tests/test_diagnosis_eval.py) 26 项通过，完整 SDK 202 项通过，Ruff 通过。首轮对照仍为 8 条通过、17 条失败、2 条复核。使用说明中的三条命令也逐条执行成功。

| 运行 | 通过 / 计划 | 运行号 | 结论 |
|---|---:|---|---|
| 显式 dev | 11/11 | 033fc9f395e844b2927174b5e6bb58bc | smoke_passed |
| 独立 holdout | 9/9 | 3095deb32973489197e3488284a461ab | smoke_passed |
| all | 20/20 | a7e7d0679fb84a1aa34dd5a954c3ab91 | smoke_passed |
| 同版 all 重复对照 | 20/20 | 90128493a355498fa7fd17ed4cbb052c | gate_passed，20 对均通过 |

本轮报告保留在本地 `build/diagnosis_eval/round2/`。复验时另建新目录，避免冲突。

```bash
source .venv/bin/activate
export PYTHONPATH=src:tests
python -m unittest tests.test_diagnosis_eval -v
python -m unittest discover -s tests -v
ruff check .
python -m tests.diagnosis_eval.calibration
mkdir -p build/diagnosis_eval
out=$(mktemp -d build/diagnosis_eval/check-XXXXXXXX)
for split in dev holdout all; do
  python -m tests.diagnosis_eval.runner --mode offline-smoke --split "$split" --out "$out/$split.json"
done
python -m tests.diagnosis_eval.runner --mode offline-smoke --split all --compare "$out/all.json" --out "$out/repeat.json"
```

SDK、提示词、题集、标准答案、冻结协议、原基线及手册评测均未变更。语义规则只覆盖常见表达，不能可靠区分任意复杂否定或多事件叙述。电压换算针对当前单触发点题，未扩展为通用单位系统。输出保护针对覆盖和常规写入异常，进程被强制终止时不保证两个文件同时完整。未调用真实模型，未改变首轮人工复核状态。

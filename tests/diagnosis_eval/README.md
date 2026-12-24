# 诊断评测入口

从仓库根目录运行。离线模式使用脚本模型、冻结遥测和临时手册索引，验证工具与评分流程。脚本通过率不能推断真实模型的诊断质量。

| 目的 | 参数 | 结果 |
|---|---|---|
| 开发调试 | 省略 `--split` 或指定 `--split dev` | 11 题 |
| 独立回放留出集 | `--split holdout` | 9 题，保持与调试分开 |
| 全量冒烟 | `--split all` | 20 题，分列两组结果 |
| 逐题 A/B | 在相同划分上增加 `--compare <基线.json>` | 按题号和题次比较，并执行回归门禁 |

## 离线示例

在 Bash 中先跑默认开发集，再用全量结果作为同版重复对照。省略 `--out` 时自动在 `build/diagnosis_eval/` 下生成唯一文件名。显式指定时，JSON 和同名 Markdown 都必须是新文件，任一已存在会在运行前退出。

```bash
export PYTHONPATH=src:tests
python -m tests.diagnosis_eval.runner --mode offline-smoke
mkdir -p build/diagnosis_eval
out=$(mktemp -d build/diagnosis_eval/run-XXXXXXXX)
python -m tests.diagnosis_eval.runner --mode offline-smoke --split all --out "$out/base.json"
python -m tests.diagnosis_eval.runner --mode offline-smoke --split all --compare "$out/base.json" --out "$out/repeat.json"
```

`--split all` 只选题，单独使用不会读取历史基线。A/B 默认 `--variable repeat`，模型与运行时均固定。仅换模型时用 `--variable model`，仅换 SDK 时用 `--variable runtime`。比较双方的模式、试验次数、题集、夹具、评分器与评测代码摘要、价格表和请求设置需一致。更换评分器后应先在相同输出上复核判定，再建立同版对照。

[冻结协议](protocol_v1.json) 和 [旧报告](baseline_offline.json) 保留历史口径。协议中的默认全量描述适用于旧入口。当前命令拒绝将旧版报告与新版直接比较。

## 读结果

Markdown 列出逐题结果和可用的 A/B 差异，JSON 保留断言、关键风险、证据 ID 与用量。即使总通过率相同，无依据归档等关键问题也会拦截。退出码 0 时检查 `verdict`，`smoke_passed` 表示脚本通过，`gate_passed` 表示 A/B 通过，`completed_only` 表示无基线的 live 运行完成。退出码 1 表示质量或门禁未通过，2 表示参数、输出路径或报告兼容性错误，3 表示执行未完成，4 表示用量缺失。

## 新评测的离线试点

独立运行 [pilot](pilot.py) 同时复核评分器和模拟场景。原 runner 仍使用 v2。下例需要一个全新的输出目录，不读取环境中的模型凭据。

```bash
export PYTHONPATH=src:tests
out=$(mktemp -d)
python -m tests.diagnosis_eval.pilot --out "$out/run" --controls --trials 3 --requests 144
```

- `dev.json` 是封闭的合成重判包。调用 `pilot.compare_judges(Path(...))` 可在同一批输出上重判，无需重新执行脚本。摘要不符或缺件时拒绝重判。
- `review.jsonl` 是按内容摘要排序的 12 条盲审材料。仅将此文件交给独立复核人，保留 sample_id，填写 decision（pass、fail 或 review）及 reason。不要随附含候选标签的 dev.json 或 report.json。只含本次合成样本，不包含历史待复核的 19+2 条。
- `report.json` 的 judges.matrices 按候选标签分行、评分器输出分列。rows 可按 sample_id 查判定和字段位置。评测规则只针对旧 Stage J 的固定题型。
- 新场景单独看 runs 和 summary。4 对开发场景加 4 条等义对照，每次脚本 4 个模型请求，按 3 次重复共 144 个脚本请求。检查触发、可见摘录、续页和发生改变的证据。每次使用全新会话，绝不把判定卡输入模型。脚本末轮仅返回流程说明，完成记 review。这里的完成数不能解释为诊断成功数。
- 退出码 0 表示脚本执行及可见证据检查完成，1 表示证据检查失败，2 表示参数、冻结包或输出错误，3 表示执行不完整。可用 `--requests 5` 注入批次中断。请求与费用测试仅用脚本模拟，该命令不接入付费服务。

[实施计划](../../docs/plans/2026-12-24-001-diagnosis-evaluation.md) · [试点进度](../../docs/progress/2026-12-24-006-eval-pilot.md)

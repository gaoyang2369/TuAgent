# 批次 A 联合回归与归档

[002 诊断评分](../../progress/2026-12-23-002-eval-scoring.md) · [003 上下文投影](../../progress/2026-12-23-003-context-projection.md) · [004 手册检索](../../progress/2026-12-23-004-retrieval-benchmark.md)

## 验证结果

按 004、003、002 顺序集成。复审提交依次为 `47f0ca1`、`a093809`、`566d34b`。两次同步主线仅需人工合并进度和证据索引，保留三个专项的状态和报告链接。

在 Linux、Python 3.12.9、Ruff 0.15.21 下，使用各自工作目录的 `src` 和 `tests` 作为 PYTHONPATH。以下结果来自提交前的合并工作区，表中列出对应的本地合并提交。

| 集成范围 | 提交 | python -m unittest discover -s tests -v | ruff check --no-cache . |
|---|---|---|---|
| 004 + 003 | `2c34252` | 226 通过 | 通过 |
| 004 + 003 + 002 | `c002b74` | 242 通过 | 通过 |

- 诊断评测按[离线回放步骤](../../../tests/diagnosis_eval/README.md)运行两次全量，每次通过 20/20，同版逐题对比为 `gate_passed`。
- 按[真实资产复跑步骤](2026-12-23-008-retrieval-assets.md)运行 public-v2 的 default 和 rules_items。两组各完成 38 题。与第二轮报告逐题比对执行状态、质量、返回状态、候选命中、检索名次、支持名次和误收，76 条记录一致。
- 本轮未调用真实模型或向量服务。诊断候选标注和新留出题仍需独立复核。

## 本机归档

相对仓库根目录，报告位于 `../TuAgent-assets/reports/batch-a/`，仅本机保留。

- `eval-scoring/diagnosis_eval/round2/` 和 `retrieval-benchmark/round2/` 保存第二轮逐题结果。两棵报告目录共 71 个文件，可在归档根目录执行 `sha256sum -c SHA256SUMS` 校验。
- `integration/` 保存联合测试日志，`integration/premerge/` 保存合入前诊断与检索报告。
- 手册、索引、留出草案继续使用 `../TuAgent-assets/manual-eval/`。已按 008 的五个摘要校验，另核对了 Worktree 内的两份草案与外部副本一致。

# 007 检索排序与可见摘录优化 · 离线规则实验完成，保留旧行为

[实施计划](../plans/2026-12-23-007-evidence-selection.md) · [会话指令](../architecture/2026-12-23-003-batch-b-worktrees.md) · [任务索引](README.md) · P1 · 批次 B

**开发时工作位置**　`perf/2026-12-23-007-evidence-selection` · `../TuAgent-evidence-selection`，基线 `78e6b3a`。

**起点**　[004 规则基线](../evidence/quality/2026-12-23-008-retrieval-assets.md)可复跑。本次核对 `../TuAgent-assets/reports/batch-a/retrieval-benchmark/round2/public-v2-rules.json`。下列公开样本仅用于排查和回归。

**集成**　[PR #6](https://github.com/gaoyang2369/TuAgent/pull/6) 已合入 main（`35a7989`）。[联合回归与归档](../evidence/quality/2026-12-23-018-batch-b-integration.md)。下文的 `build/` 路径相对本机归档 `../TuAgent-assets/reports/batch-b/007-evidence-selection/`。

## 子任务

- [x] **T01** 复现规则组逐题结果。b08 两组都排第 2 但摘录不支持，核对实际可见原句。b19 在 default 候选命中但未进前五，在 rules_items 第 3 且支持。b01、b03、b06、b07 两组均无候选命中，旧 fusion 的 b03 成功对照不适用于本轮规则组。
- [x] **T02** 用独立合成条款补排序、截断、跨页、重复和多证据回归，检查精确代码与拒答。保留 dev 的 d207、d209 为 `review`。
- [x] **T03** 在 dev 固定候选比较排序，固定顺序比较摘录。先定位首个丢失环节，再决定是否需要代码改动。
- [x] **T04** 冻结参数后复跑四种改法，逐题列出损失阶段、收益、退化、误收和成本。对缺少有效向量组的部分注明未评。
- [x] **T05** 跑 SDK 全套和 Ruff，记录可复跑命令、报告和取舍。给 010 交付候选设置或放弃原因，保持现有默认策略。

## 交接

- [规则验收、逐题表和复跑命令](../evidence/quality/2026-12-23-011-evidence-selection.md)。只读资产，正式报告与摘要保留在 `build/selection/`。006 已完成[冻结四组对照](../evidence/quality/2026-12-23-013-embedding-benchmark.md)。该报告核验既有向量策略，007 的排序与摘录改法仅在规则组试验。
- 给 010 保留现行 SDK 默认与可选策略。排序出现三道通过转失败，摘录收益限于英文，public-v2 中文支持净增不足。无运行时改动，不需要回退操作。

### T01～T02 阶段核验

- `build/selection/{public-v2,dev}-rules.json` 对照批次 A 第二轮，仅排除逐题 ms，分别 76/76、20/20 一致。b08 的 default 在第二句中断，rules_items 只取第一句。b19 的 cause 在 default 排 9，在 rules_items 先因意图加分排 3，再通过过滤。b01、b03、b06、b07 两组均无倒排候选。
- [合成页用例](../../tests/test_manual_selection.py)覆盖同页重复条款、独立 ID、跨页、双码、查码、截断与拒答。专项 36 项、SDK 全量 245 项和 Ruff 通过。
- dev 的 d201、d202、d204、d205 无候选。d203、d206 两组均进前五，只有 rules_items 的 d203 选中概述而漏掉列表项。只在测试入口比较代码重复对前五的影响及完整分句的选择。

### T03 冻结

[测试入口](../../tests/manual_eval/selection_experiment.py) SHA-256 为 `0c37ba28c8cb9e06b108e8568fc549dc22793d42fb5da0162048b588eaa4787c`。只在 dev 试验一套规则。排序在各路前 20 内稳定延后相同代码的后续条款，保留所有候选及过滤。摘录只在无显式代码、参数、数字和属性约束时，选标题外匹配特征数至少 2 且严格胜出的原文分句。沿用 24 词及 280 字符上限。

`build/selection/dev-trial/` 中原版、仅排序、仅摘录、组合的支持数分别为 default 2/2/2/2 和 rules_items 1/1/2/2（各 6 道可答）。仅 d203 改善，误收均 0/1，d207、d209 待复核。没有排序收益，摘录改善仅一例。冻结上述两个变量供回归，SDK 不变。专项 39 项、SDK 全量 248 项及 Ruff 通过。

### T04～T05 回归与验收

- 冻结提交 `7e5a39d`，四个划分、两种规则、四种实验完成 872/872 条。原版 218 条与归档除耗时外完全一致。回放核对 1,420 条可见摘录，均能定位到索引原文和对应 PDF 页。每种策略与改法查码 6/6，误收、误拒不变。
- default 排序在 public-v2 改善 b19，但两组 b08 均丢失前五。default 在 regression 改善 H08-en，退化 H05、H12、H09-en。仅摘录的新增支持为 rules_items 的 d203、D16 和 default 的 D16、H11。组合未避免排序退化。两组 section12 均无支持增益。
- 专项 33 + 6 项、SDK 全量 248 项和 Ruff 通过。未评真实向量、模型回答和留出集。本地报告已按 `build/selection/SHA256SUMS` 核验。

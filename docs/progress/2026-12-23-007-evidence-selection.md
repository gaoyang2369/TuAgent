# 007 检索排序与可见摘录优化 · 进行中

[实施计划](../plans/2026-12-23-007-evidence-selection.md) · [会话指令](../architecture/2026-12-23-003-batch-b-worktrees.md) · [任务索引](README.md) · P1 · 批次 B

**工作位置**　`perf/2026-12-23-007-evidence-selection` · `../TuAgent-evidence-selection`，基线 `78e6b3a`。

**起点**　[004 规则基线](../evidence/quality/2026-12-23-008-retrieval-assets.md)可复跑。先读 `../TuAgent-assets/reports/batch-a/retrieval-benchmark/round2/public-v2-rules.json`。下列样本用于排查和回归，禁止用来调参。

## 子任务

- [x] **T01** 复现规则组逐题结果。b08 两组都排第 2 但摘录不支持，核对实际可见原句。b19 在 default 候选命中但未进前五，在 rules_items 第 3 且支持。b01、b03、b06、b07 两组均无候选命中，旧 fusion 的 b03 成功对照不适用于本轮规则组。
- [x] **T02** 用独立合成条款补排序、截断、跨页、重复和多证据回归，检查精确代码与拒答。保留 dev 的 d207、d209 为 `review`。
- [ ] **T03** 在 dev 固定候选比较排序，固定顺序比较摘录。先定位首个丢失环节，再决定是否需要代码改动。
- [ ] **T04** 冻结参数后复跑四种改法，逐题列出损失阶段、收益、退化、误收和成本。对缺少有效向量组的部分注明未评。
- [ ] **T05** 跑 SDK 全套和 Ruff，记录可复跑命令、报告和取舍。给 010 交付候选设置或放弃原因，保持现有默认策略。

## 交接

- 使用只读冻结资产，写入本专项独立输出。规则实验可立即开始。向量结论另需同版模型和可比报告，未满足时保留待验，不把规则回退计入向量组。
- 记录策略版本、输入摘要、固定条件、各划分逐题表和回退方式。不能只凭公开题改善提出上线结论。

### T01～T02 阶段核验

- `build/selection/{public-v2,dev}-rules.json` 对照批次 A 第二轮，仅排除逐题 ms，分别 76/76、20/20 一致。b08 的 default 在第二句中断，rules_items 只取第一句。b19 的 cause 在 default 排 9，在 rules_items 先因意图加分排 3，再通过过滤。b01、b03、b06、b07 两组均无倒排候选。
- [合成页用例](../../tests/test_manual_selection.py)覆盖同页重复条款、独立 ID、跨页、双码、查码、截断与拒答。专项 36 项、SDK 全量 245 项和 Ruff 通过。
- dev 的 d201、d202、d204、d205 无候选。d203、d206 两组均进前五，只有 rules_items 的 d203 选中概述而漏掉列表项。下一步只在测试入口比较代码重复对前五的影响及完整分句的选择。

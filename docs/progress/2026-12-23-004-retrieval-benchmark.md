# 004 手册检索评测复现与新题集 · 规则已复现，006 已验证向量，留出待复核

[实施计划](../plans/2026-12-23-004-retrieval-benchmark.md) · [并行开发说明](../architecture/2026-12-23-002-batch-a-worktrees.md) · [任务索引](README.md) · P0 · 批次 A

**前置**　无前置开发依赖。

**负责**　tests/manual_eval/、离线检索评测用例。

**开发时工作位置**　分支 `test/2026-12-23-004-retrieval-benchmark`，目录 `../TuAgent-retrieval-benchmark`。

[历史逐题复核](../evidence/quality/2026-12-23-002-retrieval-recount.md)

## 子任务

- [x] **T01** 从逐题记录重算历史漏斗，列出失败题和各分母。
- [x] **T02** 补齐环境清单与错误分类，交付 006、007 使用的运行格式。
- [x] **T03** 独立复跑规则基线，验证正式向量组不会静默回退。
  - [x] 合成索引跑通四组，验证故障可区分、降级不可比。
  - [x] 真实规则基线复现。正式向量服务验证见下方第二轮记录。
- [ ] **T04** 整理开发、公开回归、新留出划分，复核每个必需证据组。
  - [x] 109 条旧题逐组结构检查、重复排查及 12 题隔离草案。
  - [x] 旧题 77 个候选项的页码、原文及索引条目全部匹配。
  - [ ] 独立人工复核每组含义、替代证据和拒答依据，核对跨版本材料，冻结后再运行。
  - 原始题面、空白复核表和候选材料已保存在仓库外的 `../TuAgent-assets/manual-eval/holdout/holdout-v3-draft-1/`，均未入 Git。
- [x] **T05** 校准面试指南中的分母和默认策略表述，归档四组的可比状态。

## 第二轮审查与实测

- [x] 保留困难负例尝试与完成口径，新增待复核数和可评分误收数、误收率，零分母为 null。
- [x] 评分前校验 5 条、24 词、280 字符上限，兼容 SDK 首尾截断标记。边界与超限失去可比性用例通过。
- [x] 在仓库外建立独立副本，核对 PDF、语料、矩阵和 77 个证据片段。
- [x] 在 ca13aa9 运行 dev、public-v2、regression、section12。两组各完成 109/109，public-v2 命中、支持、误收逐题复现。
- [x] 仅核对静态 PDF 与索引，为 12 道草案单独准备 candidate-evidence.json，均未定稿。
- [x] 006 已验证实时模型摘要与短句向量，完成[冻结四组对照](../evidence/quality/2026-12-23-013-embedding-benchmark.md)。

## 交接

[批次 A 联合回归与归档](../evidence/quality/2026-12-23-009-batch-a-integration.md)

- [本轮真实资产与规则复跑](../evidence/quality/2026-12-23-008-retrieval-assets.md) · [首轮离线验收](../evidence/quality/2026-12-23-003-retrieval-benchmark.md)。专项 20 项，全量 206 项，Ruff 通过。
- 副本位于 `../TuAgent-assets/manual-eval/`，含 pdf、index、holdout/holdout-v3-draft-1。逐题报告已归档至 `../TuAgent-assets/reports/batch-a/retrieval-benchmark/round2/`。冻结题集与正式索引原件未改动。
- 服务阻塞已解除　批次 A 的 tags 和 embed 请求曾被拒绝。批次 B 复验的 16 个划分与策略组合均可比。历史 section12 的两次 fusion 完成 0/7，不能替代本轮实测。
- 题集阻塞　需独立复核人确认草案和替代项，补齐获准的旧固件及版次依据。d207、d209 继续标为 review，修订须另起版本。
- 集成注意　保留并行分支索引条目，已复核当天证据编号并通过集成回归。不得将本轮结论用于开启向量或切换默认策略。

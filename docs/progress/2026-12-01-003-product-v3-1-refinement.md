# v3.1 实机精修 · 已收尾，待实机复验

[实施计划](../plans/2026-12-01-003-product-v3-1-refinement.md) · [返回索引](README.md) · 起始提交 `d0329be`

终期清理移除了旧组件及其测试。前端用例从 199 降至 160，保留 19 项模拟 E2E。

## 待复验

- [ ] 结合 [v3 真实模型场景](2026-12-01-002-product-v3-upgrade.md)，复核六章节、图表数值及工程措辞，单独记录模拟与真实调用结果。

## 已完成

- [x] **F** 修复时间窗参数、健康统计截断和工具回执。[验收](../evidence/v3.1-refinement/2026-12-01-016-product-v3-1-stage-f-verification.md) `187d7db`
- [x] **G** 验证规划、图表容错与多版次引用。[验收](../evidence/v3.1-refinement/2026-12-01-017-product-v3-1-refinement-verification.md) `b0e716b`
- [x] **收尾** 清理旧组件，修复证据校验并适配验收脚本。[验收](../evidence/v3.1-refinement/2026-12-01-018-product-v3-1-final-cleanup-verification.md) `532d601`

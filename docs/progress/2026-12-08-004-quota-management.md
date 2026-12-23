# v5.3 配额与用量 · Q1、Q2 已验收

[实施计划](../plans/2026-12-08-004-quota-management.md) · [返回索引](README.md) · 起始提交 `dfca600`

按 UTC 日期核对用量。零表示不限额，传 `null` 恢复默认。启用金额限额前需配置 `MODEL_PRICING_JSON`。

## 已完成

- [x] **Q1** 统一零值与恢复默认语义，验证批量查询和管理权限。[验收](../evidence/v5.3-quota-management/2026-12-08-012-quota-api.md) `03a60b2`
- [x] **Q2** 接入管理弹窗、UTC 用量明细与个人余额。[验收](../evidence/v5.3-quota-management/2026-12-08-013-quota-ui.md) `56bd619`

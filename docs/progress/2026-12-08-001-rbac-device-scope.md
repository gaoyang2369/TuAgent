# v5.0 权限与设备隔离 · P1～P3 已验收

[实施计划](../plans/2026-12-08-001-rbac-device-scope.md) · [返回索引](README.md) · 起始提交 `32e15fa`

历史工程师升级后从空设备范围开始，需管理员分配。旧记录缺少设备来源时，回放和幂等重放按 P2 的保守规则复核。迁移往返使用临时 SQLite，MySQL 核对离线 DDL。

## 已完成

- [x] **P1** 迁移至 0005，验证三角色和 REST 设备权限。[验收](../evidence/v5.0-rbac/2026-12-08-002-rbac-stage-p1.md) `e37c8be`
- [x] **P2** 按能力装配工具与规程，拦截越权参数。[验收](../evidence/v5.0-rbac/2026-12-08-003-rbac-stage-p2.md) `501bf0f`
- [x] **P3** 验证设备分配、游客与空权限界面。[验收](../evidence/v5.0-rbac/2026-12-08-004-rbac-stage-p3.md) `a1559da`

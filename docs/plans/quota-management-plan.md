# TuAgent v5.3 配额与用量管理闭环实施计划

> **关联技术规范**：[v5.3 配额与用量管理闭环技术规范](../architecture/quota-management-spec.md)
>
> **关联决策记录**：[ADR-015](../product/product-decisions.md#adr-015v53-配额与用量管理闭环管理员可视化配额配置按日用量明细与个人额度透明化)
>
> **前置基线**：v5.2.1 单入口实时语音输入已验收（commit `7a88af2`）。零数据库迁移、零 `src/tuagent/` 核心 SDK 改动、零只读 `dcma` 写操作。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage Q1** | 后端配额语义统一（`0` = 不限、`null` = 恢复默认）、`/admin/users` 批量聚合配额摘要、`/admin/usage/summary` 附带用户名 | `backend/app/services/quota_service.py`、`user_service.py`、`schemas/users.py`、`api/v1/users.py`、`tests/test_rate_limit_and_quota.py` | ✅ 已验收 |
| **Stage Q2** | 前端管理后台配额配置弹窗与按日用量明细、个人账户 Popover 额度展示、超限指引与全量回归验收 | `frontend/src/api/types.ts`、`admin.ts`、`auth.ts`、`pages/AdminPage.tsx`、`components/AppLayout.tsx`、`styles.css`、单测、Playwright E2E 与验收文档 | ✅ 已验收 |

---

## Stage Q1：后端配额语义统一与列表/汇总聚合

### Q1.1 任务拆解
- [x] **统一 `daily_token_limit = 0` 不限额语义（`backend/app/services/quota_service.py`）**：
  - `current_quota()`：当有效 `daily_token_limit == 0` 时，`remaining_tokens` 返回 `None`（与 `daily_cost_limit_usd == 0` 返回 `remaining_cost_usd: None` 保持一致）。
  - `check_admission()`：仅在 `remaining_tokens == 0` 或 `remaining_cost_usd` 剩余为 `0` 时拒绝 `429 QUOTA_EXCEEDED`（`None` 视为不限额）。
  - 新增批量查询辅助函数（如 `list_user_quotas(db, user_ids, settings)`），以 2 条批量 SQL 计算指定用户集合当日已用 Token/费用、生效上限、剩余量、是否自定义及 `overrides`（避免 N+1 查询）。
- [x] **扩展用户列表与用量汇总响应（`backend/app/schemas/users.py`、`user_service.py`、`api/v1/users.py`）**：
  - 新增 `QuotaOverrides`、`UserQuotaSummary`、`QuotaDefaults` Pydantic Schema。
  - `ManagedUser` 增量增加 `quota: UserQuotaSummary` 字段；`UserPage` 增量增加 `quota_defaults: QuotaDefaults` 字段；`GET /api/v1/admin/users` 传入 `settings` 填充该信息（保持 `Profile` 继承关系或清晰拆分以免破坏 `/users/me` 既有结构）。
  - `quota_service.usage_summary()` 通过 `outerjoin(User, User.id == RunTrace.user_id)` 附带 `username` 与 `display_name`，保留全部既有统计字段。
- [x] **后端测试与校验（`backend/tests/test_rate_limit_and_quota.py`、`test_rbac_and_devices.py`）**：
  - 新增单测：`daily_token_limit = 0` 不拦截运行且 `remaining_tokens is None`；显式 `null` 恢复系统默认；`GET /api/v1/admin/users` 返回批量 `quota` 与 `quota_defaults`；`GET /api/v1/admin/usage/summary` 返回 `username` / `display_name`；非管理员访问仍返回 `403`。
  - 核对 `docs/architecture/api-contract.md` 一致性。

### Q1.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
```
- 无修改 `src/tuagent/`、`frontend/` 与数据库迁移文件；全部测试与 Ruff 通过后做 Stage Q1 本地原子提交。

---

## Stage Q2：前端管理端配额可视化、按日用量明细与个人额度透明化

### Q2.1 任务拆解
- [x] **API 与类型封装（`frontend/src/api/types.ts`、`admin.ts`、`auth.ts`）**：
  - 补充 `QuotaStatus`、`UserQuotaSummary`、`QuotaDefaults`、`QuotaPatch`、`DailyUsageSummary` 类型定义。
  - `adminApi` 新增 `updateUserQuota(id, data)`（`PATCH /admin/users/${id}/quota`）与 `usageSummary(day?)`（`GET /admin/usage/summary`），扩展 `users()` 返回 `UserPage` 含 `quota_defaults`。
  - `authApi`（或 `usersApi`）新增 `quota()`（`GET /users/me/quota`）。
- [x] **管理后台配额列、配额配置弹窗与按日用量卡片（`frontend/src/pages/AdminPage.tsx`、`styles.css`）**：
  - 用户管理表新增「今日配额 / 并发」列：展示 `已用 / 上限`（或 `已用 / 不限`）、紧凑用量条、并发数、自定义/已用尽徽标与「配置配额」按钮。
  - 实现 `UserQuotaModal`（复用 `DeviceAssignmentModal` 风格）：支持每日 Token 上限三态（系统默认 / 不限额 / 自定义 + `50万`、`200万`、`500万` 快捷档位）、每日费用上限（USD，标注 `0` 关闭）、最大并发数（`1～255`），提供「保存配额」与「恢复系统默认」，表单校验严谨、保存后即时刷新。
  - 新增「按日用量与费用明细」区块：UTC 日期选择器（默认今日）、汇总指标与紧凑明细表（用户、模型、运行次数、失败/错误率、输入/输出/总 Token、估算费用），支持空态、加载态、错误态与移动端横向滚动。
- [x] **个人配额展示与超限提示（`frontend/src/components/AppLayout.tsx`、`lib/errorMessages.ts` 或对应错误映射）**：
  - 账户 Popover 打开时加载 `GET /users/me/quota`，展示今日 Token 已用/上限（或不限）、紧凑进度条与已用尽提示。
  - 对 `QUOTA_EXCEEDED` 补充清晰的中文恢复指引（UTC 次日重置或联系管理员在管理后台调高配额）。
- [x] **测试、E2E、视觉检查与文档留档**：
  - 新增前端 Vitest 单测覆盖 `AdminPage` 配额展示/弹窗提交/恢复默认/按日用量切换，以及 `AppLayout` 个人配额展示。
  - 新增 Playwright Chromium E2E（模拟管理员配置配额与查看按日用量、个人 Popover 配额展示），验证 `1280px` 与 `390px` 零横向溢出并留存截图至 `docs/evidence/v5.3-quota-management/`。
  - 写入验收报告 `docs/evidence/v5.3-quota-management/quota-management-verification.md`，更新本计划勾选状态与 `docs/progress/current-status.md`。

### Q2.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
cd ..\frontend; npm run typecheck; npm run lint; npm test; npm run build; npm run test:e2e
```
- 全部测试、类型检查、Lint、E2E 与生产构建通过；不修改 `src/tuagent/` 核心 SDK 与只读 `dcma`；完成 Stage Q2 本地原子提交。

[2026-12-08 验收报告与截图](../evidence/v5.3-quota-management/quota-management-verification.md)

# TuAgent v5.3 配额与用量管理闭环技术规范

> **关联决策**：[ADR-015](../product/product-decisions.md#adr-015v53-配额与用量管理闭环管理员可视化配额配置按日用量明细与个人额度透明化)
>
> **前置基线**：v4.0 Harness Stage M（`user_quotas` 迁移 `0003` 与后端配额/用量接口）、v5.0 三角色权限体系、v5.2.1 单入口实时语音输入
>
> **核心红线**：零数据库结构迁移、零 `src/tuagent/` 核心 SDK 改动、零只读 `dcma` 写操作、零新增 npm/Python 依赖；所有管理端接口必须强制 `Admin` 鉴权，个人配额接口严格按 `current_user.id` 隔离。

---

## 1. 背景与待闭环问题

v4.0 Harness Stage M 已在后端落库 `user_quotas` 并实现每日 Token/费用配额拦截（默认 `DEFAULT_USER_DAILY_TOKENS=500000`），但实机使用中暴露出三处交互与语义缺口：

1. **管理端无配置入口**：[AdminPage.tsx](../../frontend/src/pages/AdminPage.tsx) 仅支持角色切换、账号启停与工程师设备分配，尚未对接后端已有的 `PATCH /api/v1/admin/users/{user_id}/quota` 与 `GET /api/v1/admin/usage/summary`，管理员无法在界面查看谁快超限或直接提额。
2. **个人无额度感知**：普通用户（工程师/游客）在工作台连续发起 4～5 次完整诊断耗尽默认 50 万 Token 后，才突然看到 `429 QUOTA_EXCEEDED · 今日诊断配额已用尽`，事先不知道今日已用与剩余额度。
3. **零值语义不对称**：此前 `daily_cost_limit_usd = 0` 表示“关闭金额限额（不限）”，而 `daily_token_limit = 0` 却算出 `remaining_tokens = 0` 直接锁死新运行，既与环境变量直觉冲突，也缺少直观表达“不限 Token”的手段。

---

## 2. 配额语义统一（零迁移）

保持业务库 `user_quotas` 表结构与 Alembic 修订 `0005` 不变，统一三个限额字段的契约语义（同步更新 [api-contract.md](api-contract.md)）：

| 字段 | `null`（表内空值 / PATCH 显式 `null`） | `0` | `> 0` |
|---|---|---|---|
| `daily_token_limit` | 清除个人覆写，继承全局 `DEFAULT_USER_DAILY_TOKENS` | **不限 Token**（关闭每日 Token 检查，`remaining_tokens` 返回 `null`） | 按 UTC 当日 `run_traces.total_tokens` 累计上限校验；`remaining_tokens = max(0, limit - used)`，为 `0` 时拒绝新运行（`429 QUOTA_EXCEEDED`） |
| `daily_cost_limit_usd` | 清除个人覆写，继承全局 `DEFAULT_USER_DAILY_COST_USD` | **不限费用**（关闭金额检查，`remaining_cost_usd` 返回 `null`） | 按 UTC 当日 `run_traces.estimated_cost_usd` 校验；需在 `MODEL_PRICING_JSON` 配置模型单价 |
| `max_concurrent_runs` | 清除个人覆写，继承全局 `MAX_USER_CONCURRENT_RUNS` | 不合法（范围 `1～255`） | 该用户允许同时执行的诊断运行上限 |

> **说明**：如需暂停某用户访问平台或限制诊断权限，管理端已有「账号启停 (`is_active`)」与「角色切换 (`guest`)」两个更清晰的控制面；将 `0` 统一为“不限额”彻底消除了配置歧义。

---

## 3. 后端增量契约

### 3.1 `quota_service.py` 语义修正
- `current_quota(db, user, settings)`：
  - `remaining_tokens` 改为 `max(0, tokens - used_tokens) if tokens else None`（`tokens == 0` 时返回 `None`，不触发 `QUOTA_EXCEEDED`）。
  - 新增 `has_override: bool`（或三个独立覆写标记 `overrides: { daily_token_limit, daily_cost_limit_usd, max_concurrent_runs }`），使管理端能区分“当前生效值来自系统默认”还是“管理员独立覆写”，并回显 `defaults: { daily_token_limit, daily_cost_limit_usd, max_concurrent_runs }`（或通过 `/admin/users` 返回）。
- `check_admission(db, user, settings, model_name)`：
  - 仅在 `quota["remaining_tokens"] == 0`（显式整数 `0`，不匹配 `None`）或 `quota["remaining_cost_usd"] == 0` 时抛出 `429 QUOTA_EXCEEDED`。

### 3.2 `GET /api/v1/admin/users` 批量聚合配额摘要（防 N+1）
- 在 `user_service.list_users(db, page, page_size, q, settings)` 中，针对当前页用户 ID 集合执行两次轻量批量查询：
  1. `SELECT * FROM user_quotas WHERE user_id IN (...)`
  2. `SELECT user_id, COALESCE(SUM(total_tokens), 0), COALESCE(SUM(estimated_cost_usd), 0) FROM run_traces WHERE user_id IN (...) AND started_at >= utc_day_start AND started_at < utc_day_end GROUP BY user_id`
- `ManagedUser` 增量返回 `quota: UserQuotaSummary`（向后兼容既有字段）：
  ```json
  {
    "day": "2026-12-08",
    "daily_token_limit": 500000,
    "daily_cost_limit_usd": "0.0000",
    "max_concurrent_runs": 2,
    "used_tokens": 540950,
    "estimated_cost_usd": "0.000000",
    "remaining_tokens": 0,
    "remaining_cost_usd": null,
    "is_custom": false,
    "overrides": {
      "daily_token_limit": null,
      "daily_cost_limit_usd": null,
      "max_concurrent_runs": null
    }
  }
  ```
- `UserPage` 可增量附带 `quota_defaults`: `{"daily_token_limit": 500000, "daily_cost_limit_usd": "0", "max_concurrent_runs": 2}`，方便配额弹窗展示“当前系统默认值”。

### 3.3 `GET /api/v1/admin/usage/summary?day=YYYY-MM-DD` 补齐用户可读信息
- 在现有按 `(RunTrace.user_id, RunTrace.model_name)` 聚合基础上，左连接 `User` 表（`outerjoin(User, User.id == RunTrace.user_id)`）补充返回 `username` 与 `display_name`（已删/缺失用户安全回退为空串或 `user_id`），保留既有 `user_id`、`model_name`、`runs`、`failed_runs`、`error_rate`、`input_tokens`、`output_tokens`、`total_tokens`、`estimated_cost_usd` 字段不变，保证 100% 向后兼容。

---

## 4. 前端交互与界面设计（冷白精密工业风）

严守既有设计系统（OKLCH 令牌、自研 `Modal` / `Popover` / `Badge` / `ErrorNotice` 原语、零新增依赖、`1280px` 与 `390px` 零横向溢出）：

### 4.1 管理后台用户表新增「今日配额」列与「配额配置」弹窗（`AdminPage.tsx`）
1. **用户管理表新增列「今日配额 / 并发」**：
   - 主数字（`tabular-nums`）：
     - 有限额时展示 `已用 / 上限`（如 `540,950 / 500,000`），附紧凑进度条；使用率 ≥ 85% 呈琥珀提醒，剩余为 `0` 时显示红色 `Badge`「已用尽」。
     - 不限额（`daily_token_limit === 0`）时展示 `已用 / 不限`。
   - 副行展示并发上限（如 `并发 2`）及费用上限（仅在 `daily_cost_limit_usd > 0` 时显示），若存在独立覆写则显示中性小徽标「自定义」。
   - 行内提供 **「配置配额」** 按钮（管理员对任意用户含自身均可调整配额，便于测试与运维；不触碰既有的“不可降权/停用自身”保护）。
2. **`UserQuotaModal` 配置弹窗**（复用 `DeviceAssignmentModal` 视觉结构）：
   - **每日 Token 上限**：提供三态模式选择或清晰控件——「使用系统默认（回显默认数值）」「不限额（提交 `0`）」「自定义上限（正整数，附快捷档位按钮：`50 万`、`200 万`、`500 万`）」。
   - **每日费用上限（USD）**：数字输入，标注「`0` 表示关闭金额限额，留空使用系统默认」。
   - **最大并发运行数**：整数输入（`1～255`），留空使用系统默认。
   - 底部提供 **「保存配额」** 与 **「恢复系统默认」**（显式发送 `{ daily_token_limit: null, daily_cost_limit_usd: null, max_concurrent_runs: null }`）动作；保存成功后刷新用户列表与当日用量汇总。
   - 客户端与服务端双重校验（拒绝负数、非法小数与超范围并发），失败展示 `ErrorNotice` 且保留用户输入。

### 4.2 管理后台新增「按日用量明细」区块（`AdminPage.tsx`）
- 位于「近 7 日运行趋势」与「用户管理」之间（或下方），紧凑卡片风格：
  - 顶栏含标题 **「按日用量与费用明细」**、UTC 日期选择器（`<input type="date">`，默认今日 UTC 日期）与当日汇总徽标（总运行数 / 总 Token / 总估算费用）。
  - 对接 `GET /api/v1/admin/usage/summary?day=...`，表格列：用户（`display_name` + `@username`）、模型、运行次数、失败 / 错误率、输入 / 输出 / 总 Token（`tabular-nums`）、估算费用（USD）。
  - 无数据时展示简洁 `Empty` 态（「所选 UTC 日期暂无运行记录」），移动端表格容器内横向滚动。

### 4.3 个人配额透明化与超限引导（`AppLayout.tsx` & `WorkspacePage.tsx`）
1. **侧栏账户 Popover（`AppLayout.tsx`）**：
   - 新增前端 API `authApi.quota()`（调用 `GET /api/v1/users/me/quota`）。
   - 打开账户 Popover 时自动拉取最新今日配额（或在初始加载后刷新），在现有「我的会话 / 诊断归档」下方展示紧凑的 **「今日 Token 额度」** 区块：
     - 有限额：`已用 / 上限` + 细进度条 + 剩余量；当剩余为 `0` 时以故障红高亮提示「今日配额已用尽，UTC 次日重置或联系管理员提额」。
     - 不限额：`已用（不限额）`。
2. **工作台超限报错体验（`WorkspacePage.tsx` / 错误文案）**：
   - 遇到 `429 QUOTA_EXCEEDED` 时，在既有错误提示下补充清晰中文行动指引（「今日诊断 Token 配额已用尽，将于 UTC 次日 00:00 自动重置，或联系管理员在管理后台调高配额」），不改变错误码展示与请求 ID 追踪。

---

## 5. 回归测试与验收矩阵

1. **后端测试（`backend/tests/test_rate_limit_and_quota.py` & `test_rbac_and_devices.py`）**：
   - `daily_token_limit = 0` 关闭 Token 校验、`remaining_tokens is None` 且允许发起运行；`daily_token_limit = None` 恢复系统默认值。
   - `GET /api/v1/admin/users` 返回每个用户的 `quota` 摘要与 `quota_defaults`（覆盖默认、自定义覆写、不限额、已超限四种状态），非管理员仍返回 `403`。
   - `GET /api/v1/admin/usage/summary` 正确返回 `username` 与 `display_name`，既有聚合字段不变。
   - 既有配额/并发/限流/RBAC/语音测试全通过。
2. **前端单测（Vitest）**：
   - `AdminPage`：渲染用户今日配额列（正常/不限/已用尽/自定义）、打开配额弹窗提交自定义上限 / 不限额（`0`） / 恢复默认（`null`）并验证 `PATCH /admin/users/{id}/quota` 请求体；切换日期加载 `GET /admin/usage/summary` 及空态/错误态。
   - `AppLayout`：账户 Popover 展示个人今日 Token 额度、不限额与已用尽提示。
3. **E2E 与视觉验收（Playwright Chromium）**：
   - 模拟管理员在 `/admin` 查看按日用量明细、为工程师配置配额（含设为不限与恢复默认）并核验表格即时刷新；
   - 核验 `1280px` 桌面端与 `390px` 移动端 `/admin` 页面及账户 Popover 无横向溢出，留存验收截图至 `docs/evidence/v5.3-quota-management/`。

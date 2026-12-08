# TuAgent v5.0 三角色权限体系与设备级数据隔离实施计划

> **关联技术规范**：[v5.0 权限与设备隔离技术规范](../architecture/rbac-device-scope-spec.md)
>
> **关联决策记录**：[ADR-012](../product/product-decisions.md#adr-012v50-三角色权限体系与设备级数据隔离rbac--device-scope)
>
> **执行策略**：建议开启 **独立新 Session** 专职落地 v5.0（Stage P1 → P2 → P3 原子推进），验收并本地提交后再开启下一 Session 实施 v5.1 语音交互。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage P1** | 业务库 `0005` 迁移、统一策略中心 `permission_service` 与全量 REST/Service 鉴权收口 | `backend/alembic/versions/0005_*`、`backend/app/models/tables.py`、`schemas/users.py`、`services/permission_service.py`、`auth_service.py`、`user_service.py`、`api/v1/*` | ✅ 已验收 |
| **Stage P2** | SDK 通用能力裁剪开关 + Web `AgentFactory` 角色裁剪 + `tool_guard` 设备参数硬拦截（防 Prompt 注入） | `src/tuagent/diagnosis/runner.py`、`backend/app/services/tool_guard.py`、`agent_factory.py`、`history_tool.py`、`runtime_service.py` | ✅ 已验收 |
| **Stage P3** | 前端三角色权限适配、游客/空设备引导、管理后台设备分配 UI 与全链路 E2E 验收 | `frontend/src/api/*`、`store/auth.ts`、`components/AppLayout.tsx`、`DiagnosticSuggestions.tsx`、`pages/WorkspacePage.tsx`、`MonitorPage.tsx`、`ManualsPage.tsx`、`AdminPage.tsx` | ✅ 已验收 |

---

## Stage P1：数据库迁移 `0005` 与后端 REST/Service 权限收口

### P1.1 任务拆解
- [x] **数据库模型与迁移（`backend/app/models/tables.py`、`backend/alembic/versions/0005_rbac_and_device_assignments.py`）**：
  - `User.role` 扩展为 `Enum("guest", "engineer", "admin")`，默认 `"guest"`。
  - 新增 `UserDeviceAssignment` 模型与 `user_device_assignments` 表（`uk_user_device`、`idx_user_device_table`）。
  - 严禁修改 `0001`～`0004`；验证 `upgrade head` 与 `downgrade 0004` 在 SQLite（及 MySQL 方言 DDL 核对）通过。
- [x] **注册与用户管理服务（`auth_service.py`、`user_service.py`、`schemas/users.py`、`api/v1/users.py`）**：
  - `Role = Literal["guest", "engineer", "admin"]`；`create_user()` 默认 `role="guest"`。
  - 修复 `update_user()` 自降级保护：`target.id == admin.id and ((changes.role is not None and changes.role != "admin") or changes.is_active is False)`。
  - 新增 `PUT /api/v1/admin/users/{user_id}/devices`，校验 `table_names` 均在 `device_registry.DEVICES` 白名单中，原子替换该用户设备分配。
  - `GET /users/me` 扩展返回 `permissions`、`allowed_sources`、`assigned_devices`；`GET /admin/users` 附带每用户的 `assigned_devices`。
- [x] **统一策略中心与接口拦截（`backend/app/services/permission_service.py`、`core/deps.py`、`api/v1/*`）**：
  - 实现 `get_access_policy(db, user)`、`require_capability`、`require_source_access`。
  - 接入 `/telemetry/*`（`overview` 缓存出站切片、`sources` 过滤、单设备端点校验 `403`）。
  - 接入 `/sessions/*` 与 `/runs`（创建/修改/运行/续跑均实时复验设备权限与 `guest` 的 `manual_scope` 限制）。
  - 接入 `/diagnoses/*`（`guest` 全部 `403`；`engineer` 叠加设备范围校验）。
  - 接入 `/manuals/*`（`guest` 仅读 `global` 且禁止上传/重建/删除）。
- [x] **测试与既有测试适配**：
  - 梳理既有后端测试中通过 `/auth/register` 注册并期待工程师权限的辅助夹具（改为显式创建工程师并分配所需设备，不削弱原有断言）。
  - 新增 `backend/tests/test_rbac_device_scope.py` 覆盖三角色、空设备工程师、越权访问、权限收回后旧会话续跑拦截与管理员自保护。
- [x] 同步更新 `docs/architecture/database-schema.md` 与 `docs/architecture/api-contract.md`。

### P1.2 验收标准
```powershell
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 全部后端测试与 Ruff 通过，确认无修改 `src/tuagent/` 与 `frontend/`；留档验证摘要并本地原子提交。

---

## Stage P2：SDK 能力裁剪与 Agent 运行时防越权

### P2.1 任务拆解
- [x] **SDK 通用装配参数（`src/tuagent/diagnosis/runner.py`）**：
  - `build_diagnosis_agent()` 增加可选参数 `allowed_skills: Collection[str] | None = None` 与 `enable_diagnosis_record: bool = True`。
  - 当 `allowed_skills` 非空时仅注册白名单 Skill 并同步裁剪 `skills.catalog_prompt()`；当 `enable_diagnosis_record=False` 时不注册 `submit_diagnosis_record`。
  - 补充核心单测 `tests/test_agent_capability_scope.py`，确认默认调用行为 100% 不变。
- [x] **Web 运行时工具守卫与装配（`backend/app/services/tool_guard.py`、`agent_factory.py`、`history_tool.py`、`runtime_service.py`）**：
  - 新增 `configure_tool_guard(registry, allowed_sources)`，使用 `registry.wrap_handler(...)` 对全部遥测工具与 `submit_diagnosis_record` 执行运行时 `table_name in allowed_sources` 强校验，越权返回 `is_error=True, error_code="FORBIDDEN_DEVICE"`。
  - 更新 `HistorySearch` 支持 `allowed_sources` 过滤与越权设备拦截。
  - 更新 `RunOptions` 与 `AgentFactory`：
    - `guest`：`allowed_skills=("telemetry-analysis",)`、`enable_diagnosis_record=False`、不注册 `HistorySearch`、强制 `global` 手册索引、注入只读游客边界 Prompt。
    - `engineer`：仅注入负责设备的 `device_aliases`、启用 `tool_guard`；无负责设备时允许纯手册问答，遥测工具硬拦截。
    - `admin`：全量设备与全量工具。
- [x] **防 Prompt 注入越权回归测试**：
  - 在 `backend/tests/test_rbac_device_scope.py` 增加伪造模型输出越权工具调用的测试用例：
    1. `guest` 会话中工具列表不含 `submit_diagnosis_record`、`search_diagnosis_history`，调用 `load_skill("operational-report")` 或 `load_skill("fault-diagnosis")` 失败。
    2. `engineer`（仅绑定 `DEV-01`）会话中模型被诱导调用 `query_telemetry(table_name="sim_f30002_overvoltage")` 时被 `tool_guard` 直接阻断，底层遥测数据源零查询。

### P2.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 严守 `src/tuagent/` 零 Web 依赖红线与 `dcma` 只读红线；原子提交 Git。

---

## Stage P3：前端三角色适配、管理后台设备分配与全栈验收

### P3.1 任务拆解
- [x] **类型与鉴权状态（`frontend/src/api/types.ts`、`api/admin.ts`、`store/auth.ts`）**：
  - 扩展 `Role = "guest" | "engineer" | "admin"`、`UserProfile`（含 `permissions`、`allowed_sources`、`assigned_devices`）与 `adminApi.updateUserDevices(userId, tableNames)`。
- [x] **全局导航与路由守卫（`AppLayout.tsx`、`main.tsx`）**：
  - 路由守卫增加按能力校验（`/reports` 需 `diagnosis:read_own`，`/admin` 需 `admin:manage`）。
  - 导航轨、`Ctrl+K` 命令面板与头像徽章按角色适配。
- [x] **业务页按权限呈现**：
  - `WorkspacePage.tsx` & `DiagnosticSuggestions.tsx`：游客只读提示与查询/统计类推荐卡；空设备工程师清晰引导态。
  - `MonitorPage.tsx`：游客隐藏“AI 诊断”按钮；空设备工程师展示引导空态。
  - `ManualsPage.tsx`：游客隐藏上传、重建与删除操作。
- [x] **管理后台设备分配 UI（`AdminPage.tsx`）**：
  - 用户列表角色 `Select` 支持 `游客 / 工程师 / 管理员`。
  - 新增「负责设备」列与设备分配弹窗（复选框多选 `DEV-01`～`DEV-04`），保存后即时刷新用户列表。
- [x] **单测、E2E 与证据留档**：
  - 补齐前端 Vitest 权限/设备分配单测与 Playwright 模拟 E2E 回归（覆盖 1280px / 390px 无横向溢出）。
  - 写入验收证据 `docs/evidence/v5.0-rbac/rbac-device-scope-verification.md`，更新 `docs/progress/current-status.md` 与本计划勾选状态。

### P3.2 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend; .venv\Scripts\pytest -v; .venv\Scripts\ruff check .
cd ..\frontend; npm run typecheck; npm run lint; npm test; npm run build
```
- 全部检查退出 0 后执行本地原子提交。

---

## 新 Session 启动提示词（可直接复用）

```text
请按 AGENTS.md 接手流程阅读 docs/progress/current-status.md、
docs/architecture/rbac-device-scope-spec.md 和 docs/plans/rbac-device-scope-plan.md，
按 Stage P1 → Stage P2 → Stage P3 的顺序推进 TuAgent v5.0 三角色权限体系与设备级数据隔离开发。
每个 Stage 完成后运行对应全套测试与 lint，并按规范做本地原子提交。
```

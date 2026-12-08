# TuAgent v5.0 三角色权限体系与设备级数据隔离技术规范

> **关联决策**：[ADR-012](../product/product-decisions.md#adr-012v50-三角色权限体系与设备级数据隔离rbac--device-scope)
>
> **前置基线**：v4.0 Harness Stage J～N（业务库迁移 `0004_observability_trace_ids`）
>
> **核心红线**：`src/tuagent/` 不反向依赖 `backend/` 且不引入业务角色概念；`dcma` 遥测库严格只读；一切权限判定以服务端为准。

---

## 1. 角色定义与权限边界

系统定义三种角色：`guest`（游客）、`engineer`（工程师）、`admin`（管理员）。

### 1.1 角色定位
1. **`guest`（游客，公开注册默认角色）**
   - 可查看全部已注册设备（`DEV-01`～`DEV-04`）的监控数据、实时快照、历史波形、事件与健康统计。
   - 可在工作台通过 AI 问答执行**故障码查询、全局手册检索、设备遥测数据查询与统计分析**。
   - **禁止**：执行故障诊断归档（`submit_diagnosis_record`）、生成运行状态报告（`operational-report`）、查看/导出/删除诊断报告库（`/diagnoses/*`、`/reports`）、上传/重建/删除任何 PDF 手册、检索历史诊断归档（`search_diagnosis_history`）、访问管理后台。
2. **`engineer`（工程师，由管理员分配角色与负责设备）**
   - 设备范围严格限定在 `user_device_assignments` 中分配给自己的设备列表；**未分配任何设备时默认拒绝（Deny-by-default）**，不得访问任何设备遥测。
   - 在自己负责的设备范围内，拥有完整能力：实时监控查看、遥测查询统计、故障码与手册查询（全局 + 个人私有手册上传管理）、故障诊断与归档、运行报告生成、本人诊断归档与历史检索。
   - **禁止**：查看或操作未分配设备的任何遥测、监控、会话运行或诊断归档；操作全局手册；访问管理后台。
   - **现阶段说明**：不新建工单表，`diagnosis_records` 仍按 `user_id` 个人归属隔离，同时叠加 `table_name in allowed_sources` 校验。
3. **`admin`（管理员）**
   - 拥有全部设备的全部业务能力。
   - 独享管理后台能力：查看平台总览与用量汇总、修改用户角色（`guest` / `engineer` / `admin`）与启停状态、调整用户配额、**为工程师分配/收回负责设备**、管理全局手册与 Prometheus `/metrics`。
   - 自保护约束：管理员禁止禁用自己或将自己降级为非 `admin` 角色（`role != "admin"` 均返回 `403 FORBIDDEN`）。

### 1.2 能力标识（`capabilities`）与权限矩阵

服务端由单一策略源 `permission_service.py` 派生标准能力集合，供后端鉴权与前端 `/users/me` 渲染共用：

| Capability 标识 | `guest` | `engineer` | `admin` | 说明 |
|---|---|---|---|---|
| `telemetry:read` | ✅（全设备） | ✅（仅负责设备） | ✅（全设备） | 访问 `/telemetry/*` 与 `/monitor` |
| `manual:read_global` | ✅ | ✅ | ✅ | 读取全局手册与 `lookup_drive_code` / `search_manual` |
| `manual:manage_private` | ❌ | ✅ | ✅ | 上传、重建、删除个人私有手册 |
| `manual:manage_global` | ❌ | ❌ | ✅ | 上传、重建、删除全局手册 |
| `agent:query_stats` | ✅（全设备） | ✅（仅负责设备） | ✅（全设备） | 发起数据查询、统计与查码问答 |
| `agent:diagnose` | ❌ | ✅（仅负责设备） | ✅（全设备） | 故障深度诊断与提交结构化诊断归档 |
| `agent:operational_report` | ❌ | ✅（仅负责设备） | ✅（全设备） | 生成六章节设备运行状态报告 |
| `diagnosis:read_own` | ❌ | ✅（仅负责设备） | ✅（全设备） | 访问 `/diagnoses/*` 与 `/reports` |
| `admin:manage` | ❌ | ❌ | ✅ | 访问 `/admin/*` 与 `/admin` 页面 |

---

## 2. 数据库结构变更（Alembic `0005`）

仅修改应用业务库（`tuagent_app`），严禁修改 `0001`～`0004` 历史迁移脚本。

### 2.1 修改 `users.role`
- MySQL：将 `users.role` 由 `ENUM('engineer', 'admin')` 升级为 `ENUM('guest', 'engineer', 'admin') NOT NULL DEFAULT 'guest'`。
- SQLite（离线测试）：使用 Alembic `batch_alter_table` 同步更新 `CHECK` 约束与默认值。
- 已有历史账号的 `role` 数据保持不变（原有 `engineer` / `admin` 保留，不自动降级）。
- `downgrade("0004")` 前需定义清晰回滚策略（或将残留 `guest` 显式校验/转换以避免 MySQL ENUM 截断报错）。

### 2.2 新增 `user_device_assignments` 表
```sql
CREATE TABLE user_device_assignments (
    id              CHAR(36)     NOT NULL COMMENT '分配记录 UUID',
    user_id         CHAR(36)     NOT NULL COMMENT '被分配用户 ID',
    table_name      VARCHAR(64)  NOT NULL COMMENT '设备遥测表名（对应 device_registry.DEVICES）',
    assigned_by     CHAR(36)     NULL     COMMENT '执行分配的管理员用户 ID',
    created_at      DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_user_device (user_id, table_name),
    KEY idx_user_device_table (table_name),
    CONSTRAINT fk_uda_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_uda_admin FOREIGN KEY (assigned_by) REFERENCES users (id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户负责设备分配表';
```

> **设计说明**：
> - `table_name` 必须在写入前由服务端校验存在于 `device_registry.DEVICES` 合法白名单中，非法值返回 `400 VALIDATION_ERROR`。
> - 仅对 `engineer` 生效的过滤规则由 `permission_service` 统一判断；若某用户从 `engineer` 改为 `guest` 或 `admin`，可保留或清空其历史分配记录（推荐保留记录以便恢复角色，但非 `engineer` 角色不读取该表作为限制，并在管理后台清晰标明“仅对工程师生效”）。

---

## 3. 后端服务与 API 契约增量

### 3.1 统一权限策略中心（`backend/app/services/permission_service.py`）
定义不可变策略对象：
```python
@dataclass(frozen=True)
class AccessPolicy:
    user_id: str
    role: Role                              # "guest" | "engineer" | "admin"
    allowed_sources: frozenset[TableName]   # 允许访问的遥测表名集合
    capabilities: frozenset[str]            # 允许的能力集合
```
解析规则：
- `admin`：`allowed_sources = ALL_DEVICES`，全部能力。
- `guest`：`allowed_sources = ALL_DEVICES`，仅 `telemetry:read`、`manual:read_global`、`agent:query_stats`。
- `engineer`：查询 `user_device_assignments` 得到 `allowed_sources`（过滤掉不在 `ALL_DEVICES` 的异常项），拥有除 `manual:manage_global` 与 `admin:manage` 外的全部业务能力。

辅助方法：
- `require_capability(policy, capability)`：不满足抛出 `AppError(403, "FORBIDDEN", ...)`。
- `require_source_access(policy, table_name)`：若 `table_name not in policy.allowed_sources` 抛出 `AppError(403, "FORBIDDEN", "当前账号无权访问该设备")`。

### 3.2 新增与变更的 REST 接口

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `POST` | `/api/v1/auth/register` | 公开 | 默认创建 `role="guest"` 账号 |
| `GET` | `/api/v1/users/me` | 登录用户 | 新增 `permissions: list[str]` 与 `assigned_devices: list[str]`（`table_name` 列表；`guest`/`admin` 返回全部或由前端结合 `/telemetry/sources` 展示，建议统一返回 `allowed_sources: list[str]` 与 `assigned_devices: list[str]`） |
| `GET` | `/api/v1/admin/users` | `admin` | 每条用户记录附带 `assigned_devices: list[str]`，便于后台一屏展示与编辑 |
| `PATCH` | `/api/v1/admin/users/{user_id}` | `admin` | `role` 支持 `"guest" | "engineer" | "admin"`；管理员不可禁用自己或降级为非 `admin` |
| `PUT` | `/api/v1/admin/users/{user_id}/devices` | `admin` | 幂等全量替换指定用户的负责设备列表，请求体 `{"table_names": ["sim_normal", "sim_f07900_blocked"]}`，响应返回更新后的 `user_id` 与 `assigned_devices` |

### 3.3 既有接口的权限收紧清单

1. **遥测接口（`backend/app/api/v1/telemetry.py`）**：
   - `GET /telemetry/sources`：仅返回 `policy.allowed_sources` 内的设备。
   - `GET /telemetry/overview`：`OverviewSummaryCache` 内部仍按全量 4 设备执行缓存，返回响应前按 `policy.allowed_sources` 过滤 `items`；未分配设备的工程师返回 `items: []`。
   - `GET /telemetry/sources/{table_name}/metadata|series|events|health`：入口先执行 `require_source_access(policy, table_name)`，越权返回 `403 FORBIDDEN`。
2. **会话与运行接口（`sessions.py`、`runs.py`、`runtime_service.py`）**：
   - `POST /sessions` / `PATCH /sessions/{id}`：
     - 若传入 `default_source`，校验 `require_source_access(policy, default_source)`。
     - 若角色为 `guest`，忽略或拒绝 `manual_scope != "global"`（自动收敛为 `"global"` 或返回 `403`，推荐 `POST` 默认 `"global"`、显式传 `"private"` 返回 `403 FORBIDDEN`）。
   - `POST /sessions/{id}/runs` & `POST /sessions/{id}/continue`：
     - 解析生效设备源 `effective_source = override_source or session.default_source`；若非空，必须**实时复验** `require_source_access(policy, effective_source)`（确保收回设备权限后旧会话无法继续运行）。
     - 若角色为 `engineer` 且 `allowed_sources` 为空：允许纯手册故障码问答，但若指定设备或工具尝试查遥测则明确拦截并提示“尚未分配负责设备，请联系管理员”。
3. **诊断归档接口（`diagnoses.py`）**：
   - `GET /diagnoses`、`GET /diagnoses/{id}`、`GET /diagnoses/{id}/export`、`DELETE /diagnoses/{id}`：
     - 入口校验 `require_capability(policy, "diagnosis:read_own")`（`guest` 直接 `403 FORBIDDEN`）。
     - `engineer` 列表过滤 `DiagnosisRecord.table_name.in_(policy.allowed_sources)`；单记录读取/导出/删除同时校验归属 `user_id` 与 `table_name in policy.allowed_sources`（未授权返回 `403` 或 `404`，遵循既有不泄露他人资源原则：他人记录返回 `404`，本人但设备权限已被收回的记录返回 `403 FORBIDDEN`）。
4. **PDF 手册接口（`manuals.py`、`manual_service.py`）**：
   - `GET /manuals`、`GET /manuals/{id}`、`GET /manuals/{id}/jobs`、`GET /manuals/{id}/file`：`guest` 仅可见 `scope == "global"`。
   - `POST /manuals/upload`、`POST /manuals/{id}/rebuild`、`DELETE /manuals/{id}`：`guest` 直接 `403 FORBIDDEN`；`engineer` 仅允许 `scope == "private"`；`admin` 允许 `global` + 本人 `private`。

---

## 4. Agent 运行时强约束设计（防 Prompt 注入越权）

### 4.1 核心 SDK 最小通用扩展（`src/tuagent/diagnosis/runner.py`）
**原则**：不向 `src/tuagent/` 引入任何 `role` / `guest` / `user_id` 等 Web 概念，只提供通用装配开关：
- `build_diagnosis_agent(...)` 新增两个默认保持向后兼容的可选关键字参数：
  - `allowed_skills: Collection[str] | None = None`：为 `None` 时加载全部内置 Skills；传入集合时仅将白名单内的 Skill 注册到 `SkillRegistry`（目录提示与 `load_skill` 工具同步生效）。
  - `enable_diagnosis_record: bool = True`：为 `False` 时不注册 `submit_diagnosis_record` 工具。
- SDK 的可选 `allowed_sources` 仅筛选提示中的设备别名。Web 设备鉴权由第 4.2 节的工具守卫执行。
- 现有全部 160+ 核心离线测试调用默认参数，行为 100% 保持兼容。

### 4.2 Web 装配层硬隔离（`backend/app/services/agent_factory.py` + `tool_guard.py`）

1. **按角色裁剪工具面与 Skill 面**：
   - **`guest`**：
     - `allowed_skills = ("telemetry-analysis",)`（彻底移除 `fault-diagnosis`、`diagnostic-report`、`operational-report`）。
     - `enable_diagnosis_record = False`（无归档写入通道）。
     - 不注册 `HistorySearch`（`search_diagnosis_history`）。
     - 手册索引仅加载 `global`（`manual_scope` 强制锁定 `"global"`）。
     - `extra_system_prompt` 追加只读游客纪律：仅允许回答设备遥测数据查询、统计分析与手册故障码解释；若用户要求“故障深度诊断/根因归档”或“生成设备运行状态报告/六章节运营报告”，礼貌拒绝并提示“当前为游客只读权限，请联系管理员升级为工程师账号”，**禁止口头模拟正式诊断报告或运营报告模板**。
   - **`engineer`**：
     - `allowed_skills = None`（全量 Skills），`enable_diagnosis_record = True`，注册 `HistorySearch`（传入 `allowed_sources` 过滤）。
     - `device_aliases` **仅包含 `policy.allowed_sources` 对应的子集**；若 `allowed_sources` 为空，提示当前未分配负责设备、仅可解答纯手册故障码问题。
   - **`admin`**：
     - 全量 Skills、全量工具、全量设备别名。

2. **运行时工具参数硬拦截（`backend/app/services/tool_guard.py`）**：
   - 在 `AgentFactory.__call__` 中于回执净化器外层注册 `configure_tool_guard(agent.tools, allowed_sources, diagnosis_record=diagnose)`：
   - 拦截全部携带 `table_name` 参数的工具：
     - `get_signal_metadata` (`MetadataArgs`)
     - `query_telemetry` (`QueryArgs`)
     - `summarize_telemetry` (`SummaryArgs`)
     - `find_code_events` (`EventArgs`)
     - `summarize_device_health` (`HealthSummaryArgs`)
     - `submit_diagnosis_record`（SDK 直接接收 `DiagnosisRecord`，校验 `args.table_name`）
     - `search_diagnosis_history`（强制追加 `DiagnosisRecord.table_name.in_(allowed_sources)`，且显式传未授权 `table_name` 时直接拦截）
   - 拦截返回值：
     ```json
     {
       "status": "forbidden_device",
       "message": "当前账号无权访问所请求的设备。"
     }
     ```
     以 `ToolOutput(..., is_error=True, error_code="FORBIDDEN_DEVICE")` 返回，**底层 `dcma` 与业务库查询根本不会执行**。

---

## 5. 前端 UI 适配规范

1. **Auth Store & 类型（`frontend/src/api/types.ts`、`store/auth.ts`）**：
   - `Role = "guest" | "engineer" | "admin"`。
   - `UserProfile` 增加 `permissions: string[]` 与 `assigned_devices: string[]`；封装 `hasPermission(user, cap)` 工具函数。
2. **导航轨与路由守卫（`AppLayout.tsx`、`main.tsx`）**：
   - 路由守卫支持按能力限制：`/reports` 需要 `diagnosis:read_own`（游客访问自动重定向 `/workspace`）；`/admin` 需要 `admin:manage`。
   - 导航轨与 `Ctrl+K` 命令面板隐藏无权菜单项；头像 Popover 徽章正确显示 `游客` / `工程师` / `管理员`。
3. **工作台（`WorkspacePage.tsx`、`DiagnosticSuggestions.tsx`）**：
   - 游客顶部或空态给出轻提示条：“当前为游客只读账号，支持设备数据统计与故障码查询；如需故障诊断或运营报告请联系管理员。”
   - 推荐卡片按角色分流：
     - `guest`：仅生成“故障码查询 / 近期数据统计 / 事件次数查询”类建议卡，绝不出现“诊断停机原因 / 生成 24h 运行报告”卡片。
     - `engineer`（未分配设备）：显示“暂未分配负责设备，请联系管理员在后台绑定设备；您仍可直接查询 SINAMICS G120 手册故障码”空态引导。
4. **监控页与知识库（`MonitorPage.tsx`、`ManualsPage.tsx`）**：
   - `MonitorPage`：`guest` 隐藏“AI 诊断”跳转按钮（可保留“查询数据”轻跳转或纯监控只读）；无授权设备的工程师展示清晰引导空态而不报错。
   - `ManualsPage`：`guest` 隐藏“上传手册”、“重建”、“删除”按钮，仅展示全局手册阅读列表与 PDF 预览。
5. **管理后台（`AdminPage.tsx`）**：
   - 用户管理表角色下拉支持 `游客 / 工程师 / 管理员` 三态切换（当前登录管理员行禁用自降级与自禁用）。
   - 新增「负责设备」列与「分配设备」按钮/弹窗：
     - 展示已绑定的设备徽章（如 `1# 变频电机`、`3# 变频电机`），未绑定显示中性标签“未分配”；
     - 对 `guest` / `admin` 展示语义说明（“全部设备（只读）”/“全部设备”），对 `engineer` 可点击弹窗勾选 `DEV-01`～`DEV-04` 并调用 `PUT /api/v1/admin/users/{id}/devices` 保存。

---

## 6. 回归测试与验收矩阵

1. **核心 SDK 单测**：`allowed_skills` 过滤、`enable_diagnosis_record=False`、默认参数零回归。
2. **后端安全与越权回归（`backend/tests/test_rbac_device_scope.py`）**：
   - 注册默认返回 `guest`。
   - `guest` 访问 `/diagnoses`、`/manuals/upload`、`/admin/*` 返回 `403`；`guest` 可读 `/telemetry/*` 与全局手册；`guest` 的 Agent 实例不含诊断/报告 Skills 与 `submit_diagnosis_record`、`search_diagnosis_history`。
   - `engineer` 未分配设备时 `/telemetry/sources` 与 `/telemetry/overview` 为空，直调 `/telemetry/sources/sim_normal/*` 返回 `403`。
   - `engineer` 仅分配 `DEV-01` 时：可访问 `DEV-01` 全部功能；访问 `DEV-03` 遥测/新建绑定 `DEV-03` 会话/Prompt 注入强调 `query_telemetry(table_name="sim_f30002_overvoltage")` 均被硬拦截。
   - 权限回收测试：管理员收回 `engineer` 的 `DEV-01` 后，该用户对原绑定 `DEV-01` 的历史会话再发 `POST /runs` 或 `continue` 返回 `403`。
   - `admin` 不能将自己降级为 `guest` 或 `engineer`；`alembic upgrade head` 与 `downgrade 0004` 往返无误。
3. **前端单测与 E2E**：三角色导航可见性、游客隐藏上传与诊断入口、空设备工程师引导态、管理员分配设备弹窗交互与桌面/移动端无溢出。

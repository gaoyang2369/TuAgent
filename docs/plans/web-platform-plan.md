# TuAgent 企业级 Web 平台实施计划（Phase 0 ~ Phase 5）

本计划作为整个全栈平台的执行基线。每个任务完成后请及时勾选，并在每个 Phase 结束时将验证记录沉淀到 `docs/evidence/`、更新 `docs/progress/current-status.md` 并执行 Git 提交。

---

## Phase 0：架构设计、文档体系与工程规范（已完成）
- [x] 创建根目录 `AGENTS.md`（Monorepo 红线、六类文档规范、验证要求与“每次验证完即提交 Git”原则）
- [x] 建立 `docs/` 六类结构化目录（`intent/`、`product/`、`architecture/`、`plans/`、`evidence/`、`progress/`）
- [x] 输出项目理解文档（`docs/intent/project-intent.md`）与技术选型决策（`docs/product/product-decisions.md`）
- [x] 输出系统全景架构图与目录规范（`docs/architecture/system-overview.md`）
- [x] 输出完整 MySQL 业务库表结构 DDL 与 ER 图（`docs/architecture/database-schema.md`）
- [x] 输出完整 REST + SSE 前后端 API 契约（`docs/architecture/api-contract.md`）
- [x] 完善 `.gitignore`，防止后续误提交 `.env`、`storage/`、`node_modules/`、`*.sqlite3`
- [x] 校验既有核心引擎离线测试与文档链接一致性，记录到 `docs/evidence/web-platform/phase-0/phase-0-verification.md` 并提交 Git

---

## Phase 1：后端基础骨架 + JWT 登录鉴权 + 多用户隔离（已完成）
**前置依赖**：Phase 0 完成；本地或 Docker MySQL 中创建 `tuagent_app` 业务库。

### 任务清单
- [x] 初始化 `backend/` 独立 Python 项目（`pyproject.toml`、`.env.example`、`app/` 分层目录）
- [x] 接入 `SQLAlchemy 2.0 Async + aiomysql + Alembic`，编写 8 张表的 ORM 模型与首版迁移脚本 `0001_initial_schema`
- [x] 实现配置中心 `app/core/config.py`（严格区分业务库连接串与遥测库连接参数）与全局异常处理/统一错误响应结构
- [x] 实现密码哈希（Argon2/bcrypt）与 JWT Access/Refresh Token 签发、校验及吊销服务
- [x] 实现 `/api/v1/health`、`/api/v1/auth/*`（register/login/refresh/logout）、`/api/v1/users/me`
- [x] 实现 RBAC 依赖（`get_current_user`、`require_admin`）及管理员接口 `/api/v1/admin/users`
- [x] 实现初始化管理员脚本（`python -m app.cli seed-admin`）
- [x] 编写 `backend/tests/test_auth_and_isolation.py`，验证注册、登录、Token 刷新/吊销、角色权限与越权拦截

### 验收标准
- `alembic upgrade head` 在空库可无错建表。
- `pytest` 与 `ruff check backend` 全部通过；结果归档到 `docs/evidence/web-platform/phase-1/phase-1-verification.md`。

---

## Phase 2：Agent SSE 流式对话服务 + 会话与诊断归档（已完成）
**前置依赖**：Phase 1 完成。

### 任务清单
- [x] 实现 `session_service.py`：会话 CRUD、软删除、重置，以及 `messages` 表 ↔ `tuagent.messages` 无损双向映射（强校验 `user_id`）
- [x] 实现 `runtime_service.py`：
  - 基于 `asyncio.Queue` 将 `Agent.run(..., on_event=...)` 桥接为 SSE 流（严格遵循 `api-contract.md` 事件名与结构）
  - 实现 `ActiveRunRegistry` 与同会话并发锁（防止重入返回 `409 SESSION_BUSY`）
  - 实现 `/api/v1/runs/{run_id}/abort`（校验归属后调用 `agent.abort()`）与客户端断连清理
  - 实现 `/api/v1/sessions/{session_id}/continue` 显式续跑
  - 增加 15s SSE `ping` 心跳
- [x] 运行结束后事务落盘：新增 `messages`、`run_traces`（含 `TraceRecorder` 耗时与 Token 统计），并自动提取核验通过的 `DiagnosisRecord` 写入 `diagnosis_records`
- [x] 实现 `/api/v1/diagnoses` 检索、详情、删除与 Markdown 导出接口，以及 `/api/v1/traces` 接口
- [x] 编写后端集成测试（使用 fake `ModelProvider` 离线测试完整 SSE 事件流、并发锁、中途 `abort`、历史恢复与跨用户隔离）

### 验收标准
- 使用 fake provider 可离线稳定跑通全部 SSE、abort、continue 与诊断归档测试。
- 使用真实模型联调一轮 G120 故障诊断，确认数据库正确落盘 `messages`、`run_traces` 与 `diagnosis_records`。

---

## Phase 3：PDF 手册网页上传异步建库 + 遥测直连 API（已完成）
**前置依赖**：Phase 2 完成。

### 任务清单
- [x] 实现 `telemetry_service.py` 与 `/api/v1/telemetry/*` 接口：
  - 设备源列表与信号元数据
  - 波形时序 `/series`（支持 `max_points` 均匀降采样，同时保留关键极值/故障点）
  - 故障事件标记 `/events` 与设备健康概览 `/health`
- [x] 实现 `manual_service.py` 与 `/api/v1/manuals/*` 接口：
  - `POST /upload`：校验 `.pdf` 魔数、大小上限、同域 SHA-256 去重、按 `storage/manuals/global/` 与 `storage/manuals/users/{user_id}/` 隔离保存
  - 异步建库任务执行器：串行锁保护同一 `index_dir`，依次执行 `tuagent.manual.importer.import_manual()` 与可选 `build_vectors()`，实时更新 `manual_jobs` 进度与 `manuals.status`
  - `GET /{manual_id}/file`：强权限校验（`global` 或 `owner_id == current_user.id`）+ HTTP Range 支持
  - `DELETE /{manual_id}` 与 `POST /{manual_id}/rebuild`
- [x] 适配运行时手册路由：当 `manual_scope=all` 时支持同时检索全局索引与当前用户私有索引，合并摘录并保留原始页码和适用性回执
- [x] 编写测试：验证 PDF 上传校验、私有手册跨用户不可见/不可下载、异步任务状态流转与异常错误信息落库

- [x] 完成管理员七日统计与非流式模型文本回退，核实 MySQL 业务库版本 `0001`。

### 验收标准
- 工程师上传私有手册后，仅自己可见、可检索、可预览；管理员上传全局手册后全员可见。
- 遥测 `/series` 与 `/events` 接口可在 500ms 内返回可供 ECharts 直接绘制的数据。

验证结果见 [Phase 3 验证记录](../evidence/web-platform/phase-3/phase-3-verification.md)。

---

## Phase 4：React + TypeScript 企业级诊断工作台（已完成）
**前置依赖**：Phase 2（核心对话）与 Phase 3（遥测与手册 API）完成。

### 任务清单
- [x] 初始化 `frontend/`（Vite + React + TypeScript strict + Tailwind CSS + 原生语义组件 + Zustand + React Router；按本次实施要求使用 Lucide 与轻量 PDF.js Canvas）
- [x] 封装 `api/` 客户端：Bearer Token 注入、401 单飞 Refresh 与失效请求重放、`fetch` + `ReadableStream` 通用 SSE 消费器
- [x] 完成登录/注册页与路由守卫，以及企业级应用主壳（侧边栏切换：工作台 / 知识库 / 报告库 / 管理后台）
- [x] 完成**三栏核心诊断工作台（`WorkspacePage`）**：
  - 左栏：会话列表、搜索、新建/重命名/删除、设备源与时间窗/手册范围设置
  - 中栏：流式 Markdown 渲染（GFM 表格+代码）、快捷诊断模板、停止生成/继续生成按钮、**工具调用折叠时间线卡片**
  - 右栏（四标签证据工作台）：
    1. **诊断证据卡**：结构化展示 `DiagnosisRecord` + 一键导出 Markdown
    2. **遥测波形图（ECharts）**：多信号切换 + 缩放联动 + 故障触发点 `markLine`
    3. **PDF 原文溯源（PDF.js）**：点击手册引用 `[文档号 · Pxx]` 自动跳转对应 PDF 页
    4. **Trace 瀑布图**：展示各 Turn 与并行 Tool 耗时区间及 Token 统计
- [x] 完成 **PDF 手册管理页（`ManualsPage`）**：拖拽上传表单、2 秒任务进度轮询、任务历史、重建、预览与按权限删除
- [x] 完成 **历史诊断报告库（`ReportsPage`）** 与 **管理员后台（`AdminPage`）**
- [x] 运行 `npm run typecheck`、`npm run lint`、`npm run test`、`npm run build`，通过 23 项单元/组件测试及 6 项 Playwright 验收，检查桌面与移动端截图

### 验收标准
- 完整演示闭环零报错：登录 → 上传手册 → 选设备提问 → 实时看工具并发执行 → 右侧同步展示诊断证据卡 + ECharts 波形 + PDF 页码定位。

验证结果见 [Phase 4 验证记录](../evidence/web-platform/phase-4/phase-4-verification.md)。业务 UI 使用契约测试数据完成浏览器验收，真实 FastAPI 与应用业务库通过 `/api/v1/health` 代理联调；本阶段未执行真实模型诊断或真实 PDF 建库。Phase 5 展示录制前补做真实业务演示。

---

## Phase 5：安全加固、容器化部署与展示包装（已完成，Docker 运行态待外部环境验证）
**前置依赖**：Phase 4 完成。

### 任务清单
- [x] 编写两份 Dockerfile、Nginx SSE/Range/SPA 配置、Compose、自托管/外部 MySQL 配置、`.dockerignore` 与环境模板
- [x] 安全复查：CORS 明确列表与导出头、上传路径/大小、JWT 密钥及现行密码长度校验、全部业务路由鉴权覆盖与越权回归
- [x] 按本次任务明确允许的无 Docker 环境例外，完成容器配置静态校验；提供构建、迁移、运行与持久化验证步骤，不声称容器运行成功
- [x] 真实浏览器验收：注册登录 → dcma 模拟遥测与故障图 → PDF 建库/206 Range → 真实模型 SSE/工具/Trace/报告；清理账号、文件及进程
- [x] 保存两张脱敏高清截图，升级根目录 README、部署手册和简历/面试/演示材料
- [x] 全仓回归并归档 [终期验收证据](../evidence/web-platform/phase-5/phase-5-final-acceptance.md)，同步更新进度看板

运行态外部跟进：在装有 Docker 的主机执行 `docker compose --env-file .env.docker up --build`，验证 `nginx -t`、代理 SSE、SPA、Range、重启持久化；该环境验证尚未执行。Phase 5 完成范围是本次授权的配置交付、静态核验和本机真实全栈验收。

## UI v2 后续专项

- [x] Stage 1（2026-12-01）：设计令牌、5 个自研原语、实时证据纯函数与单测；前端四项验证通过，56 项单测、5 项既有页面浏览器回归通过。详见 [专项计划](frontend-redesign-plan.md) 与 [Stage 1 验证证据](../evidence/ui-v2-redesign/stage-1/frontend-redesign-stage-1.md)。
- [x] Stage 2（2026-12-01）：极简登录、56px 图标轨/52px 移动导航、二级页瘦身与 Select 接入；五项验证通过，60 项单测、8 项 E2E（排除 real FastAPI）。详见 [Stage 2 验证证据](../evidence/ui-v2-redesign/stage-2/frontend-redesign-stage-2.md)。
- [x] Stage 3（2026-12-01）：48px 会话顶栏、可折叠列表/可拖拽检查器、上下文微胶囊、对话与表格降噪、实时快照/推断波形/折叠 Trace；五项验证通过，76 项单测、10 项 E2E（排除 real FastAPI）。详见 [Stage 3 验收记录](../evidence/ui-v2-redesign/stage-3/frontend-redesign-stage-3.md)。
- [x] Stage 4（2026-12-01）：健康卡片语义与时间/数组摘要精修、波形窗口兜底、原生 dialog 快捷命令面板；五项验证通过，93 项单测、11 项 E2E（排除 real FastAPI），UI v2 全部收官。详见 [Stage 4 验收记录](../evidence/ui-v2-redesign/stage-4/frontend-redesign-stage-4.md)。

## v3 后续专项

- [x] Stage C（2026-12-01）：工作台最终回答/过程分流、自动显隐规划面板、单设备胶囊及按需引用预览；四项前端检查通过，118 项 Vitest、11 项模拟 E2E 通过。阶段依赖与剩余工作以 [v3 实施计划](product-v3-upgrade-plan.md) 为准，详见 [Stage C 验收](../evidence/v3-upgrade/product-v3-stage-c-verification.md)。

- [x] Stage D（2026-12-01）：受控 Markdown 图表（环图/柱图/单双轴趋势）、流式骨架与图表实例保留、最终回答复制/导出；四项前端检查通过，154 项 Vitest、12 项模拟 E2E 通过。详见 [v3 实施计划](product-v3-upgrade-plan.md) 与 [Stage D 验收](../evidence/v3-upgrade/product-v3-stage-d-verification.md)。

- [x] Stage E（2026-12-01）：停止/卸载取消、智能吸底、重命名与重置、防抖、确认弹窗、快捷新建刷新、引用反馈、ErrorBoundary 及 Trace 服务端分页；核心 139、后端 73、前端 177 项测试和 14 项模拟 E2E 通过。按本轮用户授权排除真实模型场景，详见 [v3 完整验收](../evidence/v3-upgrade/product-v3-upgrade-verification.md)。

## v3.1 后续专项

- [x] 终期收尾（2026-12-01）：补齐回执净化、SDK 与前端残余修复，删除 v2 死代码/样式，清理临时目录并对齐配置文档。核心 145、后端 81、前端 160 项测试与 19 项模拟 E2E 通过，部署静态校验、两端 Ruff、TypeScript、ESLint、构建全部退出 0；零新增依赖。详见 [终期收尾验收](../evidence/v3.1-refinement/product-v3-1-final-cleanup-verification.md)。

- [x] Stage F（2026-12-01）：SDK 参数与健康汇总体积修复、报告规程精简、Web 回执净化与归档链路验证；核心 145、后端 78 项测试及两端 Ruff 通过。当次仅修改 SDK、后端、测试与文档。详见 [v3.1 实施计划](product-v3-1-refinement-plan.md) 与 [Stage F 验收](../evidence/v3.1-refinement/product-v3-1-stage-f-verification.md)。

- [x] Stage G（2026-12-01）：规划与消息分流、图表容错/轴范围、引用多版次及交互收口；核心 145、后端 78、前端 199 项单测及 19 项模拟 E2E 通过，Ruff/TypeScript/ESLint/构建通过。仅前端与文档变更，零 npm 依赖新增。详见 [v3.1 完整验证记录](../evidence/v3.1-refinement/product-v3-1-refinement-verification.md)。真实模型复验另行开展。

## v3.2 后续专项

- [x] Stage H（2026-12-01）：后端只读四设备 `overview`、15 秒摘要缓存与 `events?code_field=all` 单次双字段扫描完成。核心 145、后端 114 项测试与两端 Ruff 全部通过；仅修改后端与文档，无新依赖、数据库结构、SDK 或前端变更。详见 [Stage H 验收](../evidence/v3.2-realtime-monitor/realtime-monitor-stage-h-verification.md) 与 [实时监控实施计划](realtime-monitor-plan.md)。
- [x] Stage I（2026-12-01）：前端 `/monitor`、双联波形与边界事件阴影、长窗包络/事件柱下钻、Live 四种自动暂停、全局徽点和工作台预填双向联动完成。核心 145、后端 114、前端 187 项单测及 22 项模拟 E2E 全通过，Ruff / TypeScript / ESLint / 生产构建均退出 0；1280 / 1050 / 700 / 390px 无横向溢出。仅修改前端与文档，零新依赖。详见 [Stage I 验收与截图](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md)。

- [x] v3.2 P0/P1 精修（2026-12-01）：完成索引范围与快照/字典读取优化、完成后计时轮询、预设仅刷新 series、自定义浮层与图表标注、高清事件定位；核心 147、后端 115、前端 191 项单测及 24 项模拟 E2E 全通过。真实库热 overview 最大 96.00ms，all_events 四设备中位数均 <100ms，但逐次延迟仍有长尾待复验；完整样本与五张截图见 [监控验收记录](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md#6-p0p1-精修与真实-dcma-基准2026-12-01)。

## v5.0 权限治理

- [x] Stage P1。公开注册默认游客，设备分配、归档归属和手册范围已接入 REST 服务。 [验证记录](../evidence/v5.0-rbac/rbac-stage-p1-verification.md)。

- [x] Stage P2。Agent 按权限装配工具、Skill、设备别名和手册索引，工具执行前校验设备范围。 [验证记录](../evidence/v5.0-rbac/rbac-stage-p2-verification.md)。

- [x] Stage P3。前端按账号权限显示导航、工作台建议、监控和手册操作，管理员可全量替换工程师负责设备。 [验证记录](../evidence/v5.0-rbac/rbac-device-scope-verification.md)。

## v5.1 Web 语音交互

- [x] Stage V1。语音配置、鉴权限流、工业词规范化与摘要播报接口。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md)。

- [x] Stage V2。工作台与监控页语音输入、连续追问和最终答复播报通过全栈回归。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md)。

- [x] Stage V2.1。语音上游诊断、可选离线转写、真实采样率与待命恢复修复通过回归。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#stage-v21--2026-12-08)。

- [x] 浏览器语音反馈。工作台和监控页显示麦克风电平、转写等待状态、空结果提示和未命中唤醒词的短时字幕。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#浏览器语音反馈)

- [x] Stage V3.1。实时唤醒 WS、一次性票据与本地 CPU 模型部署。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md)

- [x] Stage V3.2。三级唤醒、实时 PCM 采集及全屏语音反馈。[浏览器验收与截图](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#stage-v32)

- [x] v5.2.1。单入口语音待命、四态输入与默认关闭的后端合成扩展。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#v521-单入口语音输入)

## v5.3 配额与用量管理

- [x] Stage Q1、Q2。每日限额、用户覆写与 UTC 用量聚合已接入管理后台和账户面板。[实施计划](quota-management-plan.md) · [验收记录](../evidence/v5.3-quota-management/quota-management-verification.md)

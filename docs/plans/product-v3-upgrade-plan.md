# TuAgent v3 产品体验与核心流程重构实施计划

> **关联技术规范**：[TuAgent v3 产品体验与核心流程重构技术规范](../architecture/product-v3-upgrade-spec.md)
>
> **关联决策记录**：[ADR-008](../product/product-decisions.md#adr-008v3-产品化升级--思考过程分流规划面板自动显隐运行报告模板化与交互图表输入区瘦身及设备抽象)
>
> **执行策略**：全栈协同改造，拆解为 **Stage A ~ Stage E 共 5 个独立可验证、可回滚的原子阶段**。每完成一个阶段，必须先执行该阶段对应的全部测试与静态检查，验证通过并更新进度/证据文档后执行原子 Git 提交，再进入下一阶段。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage A** | 核心 SDK 规划工具、健康汇总三扫合一与趋势桶、校验修复及报告 Skill 模板重构 | `src/tuagent/diagnosis/plan.py`、`runner.py`、`record.py`、`skills/*/SKILL.md`、`src/tuagent/telemetry/health.py`、`tests/` | ✅ 已完成（2026-12-01） |
| **Stage B** | 后端设备台账抽象、会话默认策略、SSE `plan_update` 与 Trace 过滤 | `backend/app/services/device_registry.py`、`agent_factory.py`、`session_service.py`、`run_events.py`、`telemetry_service.py`、`diagnosis_service.py`、`api/v1/traces.py`、`backend/tests/` | ✅ 已完成（2026-12-01） |
| **Stage C** | 工作台思考过程分流、右侧规划面板自动显隐、下线实时遥测与输入区瘦身 | `frontend/src/lib/conversationView.ts`、`devices.ts`、`components/ThinkingPlanPanel.tsx`、`SessionContext.tsx`、`pages/WorkspacePage.tsx`、`ReportsPage.tsx`、`styles.css` | ✅ 已完成（2026-12-01） |
| **Stage D** | Markdown 内嵌 ECharts 交互图表组件与回答复制/导出 | `frontend/src/components/Chart.tsx`、`ReportChart.tsx`、`Markdown.tsx`、`DiagnosisEvidencePanel.tsx`、`styles.css` | ✅ 已完成（2026-12-01） |
| **Stage E** | 高价值交互细节打磨、全栈回归验收与文档留档 | `WorkspacePage.tsx`、`AppLayout.tsx`、`ManualsPage.tsx`、`AdminPage.tsx`、`main.tsx`、`docs/evidence/`、`docs/progress/current-status.md` | ✅ 已完成（2026-12-01） |

---

## Stage A：核心 Agent 能力与遥测性能地基（`src/tuagent/`）

### A.1 目标
在不破坏既有 125 项核心测试和 `src/tuagent/` 零 Web 依赖红线的前提下，完成 Agent 规划能力、单次扫表健康趋势桶、校验修复及 6 章节运行报告 Skill 重构。

### A.2 任务拆解
- [x] **新增 `update_plan` 工具**（`src/tuagent/diagnosis/plan.py` + `src/tuagent/diagnosis/runner.py`）：
  - 定义 `PlanStep` / `PlanArgs` Pydantic 严格模型并注册为非只读工具 `update_plan`；
  - `build_diagnosis_agent` 新增可选参数 `device_aliases`、`extra_system_prompt`、`enable_plan_tool=True`（保持原有签名与默认行为完全向后兼容）。
- [x] **重构 `summarize_device_health` 三扫合一与趋势桶**（`src/tuagent/telemetry/health.py`）：
  - 将状态统计、信号统计、故障事件扫描、报警事件扫描合并为单次窗口流式遍历（仅保留窗口前至多 2 条前驱查询以判定跨窗延续）；
  - 产出自适应桶宽（12..32 桶）的 `trend_buckets` 与 `event_buckets`；
  - 调整 `_bounded_content` 截断优先级：优先保障 `status_breakdown`、`fault_summary`、`alarm_summary`、`signal_stats`，超限时再精简 `trend_buckets`。
- [x] **修复 `submit_diagnosis_record` 校验缺陷**（`src/tuagent/diagnosis/record.py`）：
  - `_Evidence.collect` 补齐 `summarize_device_health` 的 `mean` 索引；
  - `_matches` 对 `time_beijing` 支持 ISO 格式归一化到毫秒级时间戳比对；
  - 对派生指标（`mean`、`rate_per_second`）放宽无害四舍五入容差，保留对编造数值、ref、页码、quote 的严格拦截。
- [x] **重构 Skills 与系统输出纪律**（`src/tuagent/diagnosis/skills/*/SKILL.md`、`runner.py`）：
  - 重写 `operational-report/SKILL.md`：固化 6 章节模板（综合健康结论 / 运行状态与可用率 / 故障与报警态势 / 关键运行参数评估 / 运维排查与整改建议 / 数据说明与核验附注）及 ```` ```chart ```` ECharts 声明式规范（严禁编造数据点，必须来自工具回执）；
  - 统一 `fault-diagnosis`、`telemetry-analysis`、`diagnostic-report` 与通用系统 Prompt 规则：
    - 多步任务先调 `update_plan`；调用工具的中间轮次**禁止输出过程旁白与校验重试自语**；
    - 面向用户统一使用设备显示名，严禁暴露 `sim_*` 表名；
    - 默认时间窗：日常查询默认最近 1 小时，运行报告默认最近 24 小时；未指定设备且无默认设备时主动简短询问，不再盲扫 4 张表。
- [x] **补充核心单元测试**（`tests/`）：
  - 覆盖 `update_plan` schema 与注册；
  - 覆盖 `summarize_device_health` 单次扫表一致性（与旧口径完全一致）及 `trend_buckets` / `event_buckets` 输出；
  - 覆盖 `record.py` 的 `mean` 校验、时间格式归一化、合理浮点容差与严格拦截负例。

### A.3 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
```
- 全部核心单元测试（含既有 125 项及新增用例）100% 通过，`ruff check .` 零错误。
- `src/tuagent/` 无任何 `backend` / `frontend` / Web 框架依赖。
- 完成原子提交：`feat(core): 新增规划工具、优化健康汇总单次扫表趋势桶并重构运行报告规程`。

验收结果（2026-12-01）：139 项核心测试全部通过（原有 125 + 新增 14），全仓 Ruff 通过；100 组混合窗口的 900 项旧实现对比全部一致。详见 [Stage A 验收记录](../evidence/v3-upgrade/product-v3-stage-a-verification.md)。Stage A 验收范围为核心 SDK，后续阶段状态见下方。

---

## Stage B：后端设备台账、SSE 规划事件与会话策略升级（`backend/`）

### B.1 目标
在后端建立统一设备台账抽象（消除 `sim_*` 与故障剧透），注入北京时间与规划 SSE 事件，优化会话默认配置与 Trace 服务端过滤。

### B.2 任务拆解
- [x] **设备台账映射层**（新建 `backend/app/services/device_registry.py`，更新 `telemetry_service.py`）：
  - 定义 4 台标准设备：`sim_normal` → `1# 变频电机`（`DEV-01`）、`sim_f07900_blocked` → `2# 变频电机`（`DEV-02`）、`sim_f30002_overvoltage` → `3# 变频电机`（`DEV-03`）、`sim_f07011_overtemp` → `4# 变频电机`（`DEV-04`）；
  - `GET /api/v1/telemetry/sources` 返回含 `device_id`、`display_name`、`description`（同步改为设备名）、`model_series`、`table_name`、`profile_version` 的结构；
  - 为 `telemetry_service.metadata()` 增加只读 TTL 内存缓存。
- [x] **Agent 工厂与会话默认策略**（`backend/app/core/config.py`、`agent_factory.py`、`session_service.py`）：
  - 新建会话默认 `default_window_mode="none"`、`default_last_seconds=None`、`manual_scope="all"`；
  - `AgentFactory` 注入 `device_aliases`、当前精确北京时间、默认时间窗策略（查询 1h / 报告 24h）、未指定设备主动澄清规则，并设置 `max_run_seconds`（默认 `180.0`，可在 `Settings` 配置）。
- [x] **SSE 规划事件透传**（`backend/app/services/run_events.py`）：
  - 当 `update_plan` 工具执行成功返回时，推送 `event: plan_update`（含 `run_id`、`sequence`、`turn`、`goal`、`steps`）；保持既有 SSE 事件契约兼容。
- [x] **Trace 服务端过滤**（`backend/app/api/v1/traces.py`、`diagnosis_service.py`）：
  - `GET /api/v1/traces` 支持可选 `session_id` 查询参数（保持 `user_scoped_query` 防越权隔离）。
- [x] **补充后端测试**（`backend/tests/`）：
  - 验证设备台账接口不暴露故障剧透文案；
  - 验证新建会话默认 `none` / `all`；
  - 验证 `plan_update` SSE 事件推送；
  - 验证 `GET /api/v1/traces?session_id=...` 过滤正确且遵守多用户隔离。

### B.3 验收标准
```powershell
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 全部后端测试与 `ruff check` 零错误通过；全仓 `ruff check .` 通过。
- 完成原子提交：`feat(backend): 新增设备台账映射、SSE 规划事件及智能会话默认策略`。

验收结果（2026-12-01）：后端 73 项测试全部通过（原有 44 + 新增 29），后端及全仓 Ruff 通过；核心 SDK、前端、根依赖和数据库模型/迁移未改动。详见 [Stage B 验收记录](../evidence/v3-upgrade/product-v3-stage-b-verification.md)。Stage B 验收范围为后端，后续阶段状态见下方。

---

## Stage C：前端工作台重构 — 思考过程分流、右侧规划面板与输入区瘦身（`frontend/`）

### C.1 目标
彻底把思考/工具过程从主对话流剥离到右侧「分析规划」面板，实现自动展开与答完自动收起，砍掉实时遥测 Tab、时间窗选择器与手册范围选择器，全站统一展示设备名称。

### C.2 任务拆解
- [x] **纯逻辑与设备名映射**（新建 `frontend/src/lib/devices.ts`、`frontend/src/lib/conversationView.ts`）：
  - `devices.ts`：`deviceDisplayName(tableName, sources)` 等工具函数，全站替代直接渲染 `table_name`；
  - `conversationView.ts`：按 `run_id` 将历史 `session.messages` 拆分为“主对话最终回答”与“该轮规划与步骤投影（`RunProcess`）”，并支持从 `update_plan` 工具回执优先提取规划，缺省时由工具调用列表降级投影。
- [x] **SSE 协议扩展**（`frontend/src/api/sse.ts`、`frontend/src/api/types.ts`）：
  - 增加 `plan_update` 事件类型与 `Source` 新字段（`device_id`、`display_name`、`model_series`）；
  - `createSseParser` 的 `JSON.parse` 增加防御性容错。
- [x] **新建 `ThinkingPlanPanel.tsx`**：
  - 展示任务目标 `goal`、垂直步骤进度清单（待执行 / 进行中动效 / 已完成 / 失败）、阶段摘要 `detail` 与当前正在执行的中文工具动作；底部提供低调折叠区供按需查看精简工具记录。
- [x] **重构 `WorkspacePage.tsx`**：
  - 主对话流严格只渲染用户消息 + 每轮最终助手回答（流式阶段若某轮收到 `assistant_tool_calls`，立即将该轮缓冲文本迁出主对话流进入右侧过程）；每条最终回答顶部提供紧凑「查看分析过程」按钮；
  - 右侧面板改为单一职责 `ThinkingPlanPanel`：移除 `分析 / 波形 / 原文` Tab、移除 `TelemetryChartPanel`、移除 `DiagnosisEvidencePanel` 常驻展示、移除默认挂载的 `TraceWaterfallPanel`；
  - 实现自动显隐状态机：空白/历史会话默认收起 → 开始思考/工具调用自动展开 → `run_end` 后停留 `1000ms` 自动收起（尊重手动开关）；
  - 手册页码引用点击改为打开按需 `<Modal>` 预览 `CitationPreview`。
- [x] **精简 `SessionContext.tsx` & 统一全站设备名**：
  - 移除时间窗口与手册检索范围胶囊，仅保留 1 枚「目标设备」胶囊；
  - 更新 `ReportsPage.tsx`、`DiagnosisEvidencePanel.tsx` 及空白会话快捷提问建议，消除 `sim_*` 原始表名展示。
- [x] **更新前端单测与 E2E**（`frontend/src/**/__tests__/`、`frontend/e2e/`）：
  - 新增 `conversationView.test.ts`、`ThinkingPlanPanel.test.tsx`；更新原受移除控件影响的断言。

### C.3 验收标准
```powershell
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```
- 四项命令全部退出 0，无类型、Lint、测试与构建错误。
- 完成原子提交：`feat(frontend): 重构工作台思考过程分流、自动显隐规划面板并精简上下文栏`。

验收结果（2026-12-01）：前端四项必验命令全部通过，118 项 Vitest（原 94 + 新增 24）、11 项模拟 Chromium E2E（排除 real FastAPI）通过；没有新增 npm 依赖。详见 [Stage C 验收记录](../evidence/v3-upgrade/product-v3-stage-c-verification.md)。后续阶段状态见下方。

---

## Stage D：Markdown 内嵌 ECharts 交互图表与报告操作增强（`frontend/`）

### D.1 目标
让运行状态报告和诊断报告正文中的 ```` ```chart ```` 声明式块无缝渲染为可悬停查看实时数据的 ECharts 交互图表，并完善回答复制与导出体验。

### D.2 任务拆解
- [x] **升级 `frontend/src/components/Chart.tsx`**：
  - 注册 `PieChart`、`MarkPointComponent`、`TitleComponent`；
  - 改为增量 `chart.setOption(option, true)` 更新，避免重建闪烁。
- [x] **新建 `frontend/src/components/ReportChart.tsx`**：
  - 实现受控声明式白名单校验与 3 种模板渲染：`donut`（运行状态分布环图）、`bar`（故障/报警分布柱状图）、`line`（多信号单/双 Y 轴趋势折线图 + 警戒参考线 + 悬停十字准星 Tooltip）；
  - 处理流式未闭合状态（骨架占位 `正在生成交互图表…`）与异常 JSON 安全降级。
- [x] **集成进 `frontend/src/components/Markdown.tsx`**：
  - 拦截 `language-chart` 代码块渲染 `<ReportChart>`；
  - 复用 Stage C 已交付的手册页码引用（如 `[A5E33839529 · P905]`）与按需 PDF 溯源弹窗；
  - 在工作台最终回答底部提供「复制回答」（可见“已复制”反馈）与「导出 Markdown」操作按钮。
- [x] **补充图表组件单测**：覆盖 3 类图表配置解析、非法输入降级、流式未闭合骨架态。

### D.3 验收标准
```powershell
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
```
- 四项命令全部退出 0。
- 完成原子提交：`feat(frontend): 支持报告内嵌 ECharts 交互图表及一键复制导出`。

验收结果（2026-12-01）：前端四项必验命令通过，154 项 Vitest（原 118 + 新增 36）、12 项模拟 Chromium E2E（排除 real FastAPI）通过；复用 ECharts 6.0，未增加 npm 依赖。三类图表安全校验、流式实例保留、引用预览与回答复制/导出已交付。详见 [Stage D 验收记录](../evidence/v3-upgrade/product-v3-stage-d-verification.md)。Stage E 验收范围与结果见下方。

---

## Stage E：交互细节打磨、全栈回归与验收留档

### E.1 目标
清扫全栈调研发现的 P1 交互与稳定性隐患，完成三端回归、本地浏览器验收与证据/进度文档闭环。

本轮按用户明确允许的既有 E2E 方式执行，排除 real FastAPI/外网实模场景；不调用真实模型或业务/遥测库。以下真实模型场景保留为后续现场复验清单，不代表本轮已验证。

### E.2 任务拆解
- [x] **高价值交互修复**：
  - 停止按钮在 `running` 全周期可用，点击立即 `controller.current.abort()` 并调用后端 abort；`AppLayout` 切页/切会话卸载时同步 abort 活跃运行；
  - 流式输出仅在用户距底部 `< 80px` 时自动滚动；
  - 会话重命名支持 `Esc` / 取消并同步自动生成的标题；重置会话同步清理右侧状态；
  - 全站搜索框（工作台会话、知识库、报告库、管理后台）统一加 `250ms` 防抖；
  - 替换原生 `window.confirm` 为自研 `<ConfirmModal>`；
  - `Ctrl+K` 新建会话后同步刷新工作台侧栏；
  - `EvidenceReference` 复制反馈改为可见视觉提示；
  - `main.tsx` 增加全局 `ErrorBoundary`；
  - 更新 `frontend/src/api/traces.ts` 改用服务端 `session_id` 参数过滤。
- [x] **全栈回归验证与本地浏览器验收**：
  - 核心 SDK：`python -m unittest discover -s tests -v` + `ruff check .`；
  - 后端：`pytest` + `ruff check`；
  - 前端：`typecheck` + `lint` + `test` + `build` + `test:e2e`；
  - 后续真实模型场景（本轮未执行）：
    1. 未选设备问“生成运行报告” → Agent 主动简明询问目标设备；
    2. 选 `3# 变频电机` 问“给出近一周运行状态报告” → 右侧规划面板自动展开实时推进、主对话无旁白/无重试自语、输出 6 章节解读报告 + 2～3 张可悬停看数的 ECharts 图表、答完自动收起右侧面板；
    3. 选 `3# 变频电机` 问“最近有没有异常？” → 默认查最近 1 小时并给出清晰中文结论。
- [x] **归档验收证据与更新看板**：
  - 写入 `docs/evidence/v3-upgrade/product-v3-upgrade-verification.md`；
  - 同步勾选本计划复选框并更新 `docs/progress/current-status.md`。

### E.3 验收标准
- 全仓三端测试、Lint、Typecheck、Build、E2E 全部通过。
- 完成原子提交：`feat: 完成 v3 产品化交互细节打磨与全栈验收留档`。

验收结果（2026-12-01）：核心 139 项、后端 73 项、前端 177 项单测及 14 项模拟 Chromium E2E 全部通过；全仓/后端 Ruff、前端 Typecheck、Lint、Build 全部通过。全部 Stage A～E 的本轮授权范围完成，详见 [v3 完整验收记录](../evidence/v3-upgrade/product-v3-upgrade-verification.md)。真实模型三场景、Docker 与生产容量验证仍按该记录列出的边界单独复验。

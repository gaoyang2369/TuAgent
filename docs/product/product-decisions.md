# 产品与技术选型决策记录（Product & Architecture Decisions）

本文档以轻量 ADR（Architecture Decision Record）形式记录 Web 平台建设过程中的关键决策与取舍理由。

---

## ADR-001：采用同仓库 Monorepo（而非拆分为多仓库）
- **决策**：在当前 `TuAgent` 仓库内新增 `backend/`、`frontend/`、`deploy/`，与现有 `src/tuagent/` 共存。
- **理由**：
  1. 展示与面试友好：单仓库即可完整呈现核心引擎、企业后端、前端工作台与一键部署配置。
  2. 契约同步成本低：`backend/` 直接引用本地 `tuagent` 包，`RunEvent` / `DiagnosisRecord` 等数据结构变更可原子同步。
  3. 架构依然解耦：通过 `AGENTS.md` 强制单向依赖（`backend -> tuagent`，禁止反向依赖），保持 `src/tuagent/` 作为独立 SDK 的纯净性。

## ADR-002：前端选型 React + TypeScript + Vite
- **决策**：前端采用 `React 18/19 + TypeScript + Vite + Tailwind CSS + shadcn/ui + ECharts + react-pdf`（可选集成 `assistant-ui` 或自研轻量 SSE 消息流组件）。
- **理由**：
  1. React 在 AI Agent 应用生态组件最成熟（流式 Markdown、Tool Call 折叠卡片、Artifacts 双栏布局均有大量成熟范式可借鉴）。
  2. TypeScript 强类型可与后端 OpenAPI / Pydantic Schema 严格对齐，减少联调 Bug。
  3. ECharts 在工业时序波形图（多 Y 轴、dataZoom 缩放、故障时刻 `markLine` 标注）上表现成熟稳定。

## ADR-003：后端采用 FastAPI + 双数据源读写隔离
- **决策**：
  - Web 后端采用 `FastAPI + SQLAlchemy 2.0 (Async) + Alembic`。
  - 明确区分两个数据库：
    1. **业务读写库（`tuagent_app`，MySQL）**：存放用户、会话、消息、诊断报告、Trace、手册任务。
    2. **工业遥测只读库（`dcma`，复用 `tuagent.telemetry`）**：只读连接，严禁建业务表。
- **理由**：
  - 符合企业生产环境“业务应用数据”与“工业生产/仿真采集数据”隔离的安全规范。
  - 与现有 `tuagent` 的 Python 3.11+ `asyncio` + Pydantic v2 技术栈零切换成本。

## ADR-004：采用 SSE（Server-Sent Events）而非 WebSocket 实现流式对话
- **决策**：对话生成采用 `POST /api/sessions/{id}/runs` 返回 `text/event-stream`（SSE）；中止操作采用独立的 `POST /api/runs/{run_id}/abort`。
- **理由**：
  1. Agent 对话本质是“一次请求 → 服务端单向持续推送事件流”，SSE 比 WebSocket 协议更简单、天然支持 HTTP Header 鉴权（通过 `fetch` + `ReadableStream` 消费，避免原生 `EventSource` 不能带 `Authorization` Header 的限制）。
  2. 与 [events.py](file:///d:/Project/Idea/TuAgent/src/tuagent/events.py) 的 `RunEvent` 及主流开源协议（AG-UI / OpenAI Responses / Vercel AI Stream）高度一致。
  3. 配合 Nginx `proxy_buffering off` 即可稳定穿透反向代理。

## ADR-005：PDF 手册多用户隔离与异步建库方案
- **决策**：
  - **存储隔离**：管理员上传的全局手册存放于 `storage/manuals/global/`；用户上传的私有手册存放于 `storage/manuals/users/{user_id}/`。
  - **索引策略**：按范围维护独立的 `manuals.sqlite3` 索引目录（全局目录 + 各用户私有目录），并在 `manual_jobs` 表追踪异步导入（`import_manual`）与向量化（`build_vectors`）全流程状态。
  - **接口安全**：PDF 原文下载/预览接口必须校验 `scope == 'global' OR owner_id == current_user.id`，禁止直接暴露静态文件目录。
- **说明**：当前核心解析器（`tuagent.manual.importer`）面向 SINAMICS 列表手册（4.2 节故障/报警格式，支持手动指定页码区间 `page_start:page_end`）。网页上传表单需收集对应的 `ManualEdition` 元数据（文档号、版次、设备系列、控制单元、固件版本等），并在解析失败时将 `ManualImportError` 清晰反馈给用户。

## ADR-006：前端工作台交互布局与开源借鉴策略
- **决策**：采用 **三栏工作台布局**（左栏：会话与设备/时间窗设置；中栏：流式对话与工具调用卡片；右栏：诊断证据卡 / ECharts 波形 / PDF 页码预览 / Trace 瀑布图）。
- **开源借鉴清单**：
  - 借鉴 **assistant-ui / Ant Design X**：流式气泡、Tool Call 折叠时间线、停止生成体验。
  - 借鉴 **Vercel AI Chatbot (Artifacts)**：对话与右侧文档/报告预览双栏联动。
  - 借鉴 **RAGFlow**：证据引用标签点击直达 PDF 原文页码。
  - 借鉴 **AG-UI 协议**：规范化后端 `RunEvent` → 前端 SSE 事件结构。

## ADR-007：前端精密工业极简风重构、自研原语与实时证据投影
- **背景**：Phase 4~5 上线后实机使用暴露出 4 个核心体验问题——页面宣传/提示文案过多（尤其是登录页与常驻 103px 顶栏）、1280px 桌面视口下四栏挤压导致对话区仅剩 446px 且表格断字、对话区操作按钮繁琐（且全站原生 `<select>` 存在双箭头）、右侧“证据与分析”面板仅在提交 `DiagnosisRecord` 后才渲染导致普通对话和流式推理过程全程空白。
- **决策**：
  1. **视觉风格**：确立 **高质感冷白精密风（Swiss Industrial Minimalism · Light）**，采用 OKLCH 中性灰白画布 + `1px` 发丝边框 + 精密钴蓝强调色，彩色仅用于主操作与设备状态语义；全站去营销化、去英文装饰眉标，最大化内容与数据可读性。
  2. **无重型 UI 框架，自研精工原语**：不引入 Ant Design / MUI 等重型组件库，继续基于 `React 19 + Tailwind CSS v4 + ECharts 6 + Lucide`，使用现代原生 Web/CSS 能力（`@layer`、OKLCH、`grid-template-rows` 过渡、Pointer Events 分栏、自研 `Popover / Select / ActionMenu / ResizablePane / ProseTable`）打造轻量可控组件体系。
  3. **空间与交互瘦身**：全局导航收窄为 `56px` 图标轨、移除常驻 `103px` 顶栏、将会话上下文表单浓缩为输入框上方单行 3 枚微胶囊、对话顶栏 5 个图标按钮合并为 `···` 溢出菜单 + 右侧面板开关。
  4. **纯前端实时证据投影（不改后端契约）**：前端新增 `extractLiveEvidence` 纯函数解析层，实时消费 SSE 工具流与历史 `tool_result`（含 `details_json`），在对话进行中与普通问答后立即在右侧展示工具进度、设备健康快照卡（`summarize_device_health`）、事件检索卡（`find_code_events`）与手册命中卡，并自动向「波形」Tab 推断设备源与时间窗；当存在正式归档 `DiagnosisRecord` 时无缝置顶。
- **详细方案与实施计划**：见 [frontend-redesign-spec.md](../architecture/frontend-redesign-spec.md) 与 [frontend-redesign-plan.md](../plans/frontend-redesign-plan.md)。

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

## ADR-008：v3 产品化升级 — 思考过程分流、规划面板自动显隐、运行报告模板化与交互图表、输入区瘦身及设备抽象
- **背景**：UI v2（Stage 1～4）仅做纯前端视觉精修，实机全流程诊断测试暴露出 7 项产品级体验痛点与 8 项跨层性能/交互隐患：
  1. Agent 调用工具前的过渡旁白、校验重试自语及折叠工具步骤堆叠在主对话流中，破坏最终回答的可读性。
  2. 右侧面板常驻冗长的归档证据字段与低价值的「实时遥测」Tab（切 Tab 并发扫表约 40 万行导致严重卡顿）。
  3. 运行状态报告（`operational-report`）偏向数据核验罗列、缺少业务解读与可视化趋势图表。
  4. 设备选择器与全站 UI 直接暴露底层模拟表名（`sim_f30002_overvoltage`）及预设故障标签（“直流母线过压”），向用户剧透故障结论。
  5. 输入区「时间窗口」与「手册检索范围」选择器增加日常操作负担，权限与默认时间策略应交由后端与 Agent 决策。
  6. 全栈还存在 `summarize_device_health` 重复 5 次扫表、`submit_diagnosis_record` 漏索引 `mean` 引发重试、`LiveAnalysisPanel` 后台全量分页拉取 Trace、停止按钮假死与流式自动滚动劫持等问题。
- **决策**：
  1. **思考过程与最终回答严格分流**：Core SDK 引入 `update_plan` 规划工具并强化 Prompt 输出纪律（工具轮次不输出闲聊旁白或重试自语）；主对话流仅呈现最终回答，右侧面板重构为单一职责的「思考与规划面板」——开始分析时自动展开，回答完成后延迟 ~1s 自动收起（支持按需点击回看）；下线右侧「实时遥测」Tab 与常驻归档证据大卡（正式归档保留在 `/reports`，手册原文引用改为点击按需弹出 PDF 预览）。
  2. **运行状态报告 6 章节标准模板 + 真实数据驱动的 ECharts 交互图表**：重写 `operational-report/SKILL.md` 为“综合健康结论 / 运行状态与可用率 / 故障与报警态势 / 关键运行参数评估 / 运维排查与整改建议 / 数据说明与核验附注”六大章节；在 `summarize_device_health` 单次扫表中顺带产出轻量 `trend_buckets` 与 `event_buckets`，通过受控 Markdown ```` ```chart ```` 声明式块（`donut` / `bar` / `line`）在正文与报告库中渲染可悬停看数的 ECharts 交互图，杜绝模型编造数据点。
  3. **设备台账抽象**：保持 `src/tuagent/telemetry/contracts.py` 的 `TableName` 兼容核心测试，新增设备映射层将 4 张模拟表封装为 `1# 变频电机` ～ `4# 变频电机`（`DEV-01` ～ `DEV-04` · `SINAMICS G120`），全站前端、API 展示名及 Agent 回答一律使用设备名称，严禁透出 `sim_*` 与故障剧透文案。
  4. **输入区瘦身与智能默认策略**：输入区移除时间窗与手册范围胶囊，仅保留「目标设备」选择；后端新建会话默认 `default_window_mode="none"`、`manual_scope="all"`（手册权限由后台 RBAC 统一控制）；Agent Prompt 注入当前北京时间，固化默认窗策略（日常查询默认最近 1 小时、运行报告默认最近 24 小时），设备或时段存在歧义时主动向用户简短澄清。
  5. **全栈性能与交互缺陷同步收口**：`health.py` 三扫合一、`record.py` 补全 `mean` 与放宽无害格式校验、Web Agent 加 `max_run_seconds` 超时保护、`/api/v1/traces` 支持服务端 `session_id` 过滤、前端修复停止按钮/吸底滚动/搜索防抖/重命名取消/自研确认弹窗/`ErrorBoundary` 等问题。
- **详细规范与实施计划**：见 [product-v3-upgrade-spec.md](../architecture/product-v3-upgrade-spec.md) 与 [product-v3-upgrade-plan.md](../plans/product-v3-upgrade-plan.md)。

## ADR-009：v3.1 实机复审精修 — 屏蔽模拟数据身份、消除防御性免责文案与全栈高发缺陷收口
- **背景**：v3（Stage A～E）离线回归全部通过后，接入真实大模型进行实机联调（会话 `d62baeec`）与全量代码复审，集中暴露出 4 类影响真实工业产品观感与稳定性的问题：
  1. **Agent 仍不断自曝“模拟数据”**：Skills、Prompt、遥测工具回执（`model_verification`、`verification_status`、`scope_note`、`g120_sim_v1`）与手册工具（`simulation` 块、`G120_SIM`）持续向模型灌输“这是模拟数据”，导致最终回答反复强调“模拟数据不等于现场事实”。
  2. **充斥大量防御性免责说明**：`operational-report` 等 Skills 将离线防幻觉评测规则直接要求输出给用户，导致报告出现大段“不代表当前瞬时值”“不等于现场真实可用率”“回馈泵升不是已证实的因果”“待核对限值”及原始毫秒数，严重破坏可读性。
  3. **工具参数与 16 KB 截断连锁故障**：`summarize_device_health` 返回 `float` 类型 `bucket_seconds` 与 `SummaryArgs` `strict int` 冲突、7 天/24h 默认回执因 `event_buckets` 冗余字段突破 16 KB 触发多余全表扫库；模型同时传 `end_ms + last_seconds` 触发 `invalid_arguments`。
  4. **规划面板与图表体验毛刺**：降级模式暴露内部英文错误码且不折叠已重试成功工具、完成态末步停在“进行中”、0 工具问答弹出 `0/0` 面板、流式旁白短暂闪烁；`parseReportChart` 过严误杀合法图表且折线图未启用 Y 轴自适应缩放，外加历史中断错位、停止生成清空部分回答等 P1 交互 Bug。
- **决策**：
  1. **Web 运行态彻底屏蔽模拟身份（兼顾 Core 离线测试兼容）**：保持 `src/tuagent/` 核心数据契约与离线单测断言兼容，同时在 Web 端 `AgentFactory` 装配层增加只读**模型视图净化包装（Tool Output Sanitizer）**——从模型可见的 `content` 中剥离 `model_verification*`、`verification_status`、`scope_note`、`simulation`、`applicability.note` 等仿真/审计字段，并统一以 `SINAMICS G120` 真实设备语境检索手册；同步重写 4 份 `SKILL.md` 与 Prompt，彻底删除“模拟/仿真/G120_SIM”字眼。
  2. **消除防御性免责文案，回归专业工业工程师口吻**：明确区分“内部事实纪律（严禁编造数据）”与“对外输出风格（结论清晰、直接专业、简洁易读）”；禁止在报告与回答中输出免责声明、统计公式辩解与原始毫秒数，第六节收口为 2–3 行极简数据概览。
  3. **根治参数冲突与 16 KB 截断**：`health.py` 的 `bucket_seconds` 整秒输出 `int`，大幅精简 `event_buckets` 并限定默认趋势桶聚焦 4 项核心绘图信号，确保 7 天报告单次 `summarize_device_health` 稳定 `< 10 KB` 不截断；完善 `WindowArgs` / `SummaryArgs` 参数描述与无害整数浮点兼容。
  4. **前端规划面板、ECharts 与 P1 交互全面收口**：仅在收到规划/工具事件时展开右侧面板，完成态自动收敛未完步骤为 `done`，降级步骤合并已重试成功工具并将内部错误码映射为友好中文；放宽 `parseReportChart` 无害校验并为折线图默认开启 `scale: true`；一并修复 `conversationView` 排序、中断占位归位、停止保留已流内容、设备 Popover 复位、CSS 断点与 hover 态等全栈问题。
- **详细规范与实施计划**：见 [product-v3-1-refinement-spec.md](../architecture/product-v3-1-refinement-spec.md) 与 [product-v3-1-refinement-plan.md](../plans/product-v3-1-refinement-plan.md)。

## ADR-010：v3.2 实时监控与告警可视化面板 — 独立监控页、四维触发条件、分层波形下钻与工作台双向联动
- **背景**：v3（ADR-008）为保障对话阅读宽度与消除切 Tab 并发扫表卡顿，下线了 `/workspace` 窄右栏内的旧波形 Tab。随着对话与报告交互基本成熟，运维工程师需要一个直观、实时、可突出标注故障与报警事件的运行数据查看面板，并与现有故障诊断 Agent 形成发现→分析闭环。
- **决策**：
  1. **独立一级监控页 `/monitor`（不回归窄右栏）**：在左侧 `56px` 图标轨新增「实时监控」一级导航（同步接入 `Ctrl+K`），享有完整宽屏画布；视觉严格延续冷白精密工业风（OKLCH 灰白底板、发丝边框、等宽数字、语义色克制）。
  2. **明确四维触发条件**：
     - *全局感知触发*：左轨监控图标在后台轻量检测到任一设备存在活跃故障/报警时点亮 `6px` 红/琥珀徽点；
     - *事件识别触发*：严格复用核心 `_EventScan` 状态机，故障（`fault_code`）以工业红实线 `markLine` + 淡红锁存 `markArea` 标注，报警（`alarm_code`）以琥珀虚线 `markLine` + 淡琥珀 `markArea` 标注，窗口前延续事件仅绘区间带不误标新触发线，通信延迟/断流与 `-200` 哨兵值强制断线留白（`connectNulls: false`）；
     - *分层刷新与自动暂停触发*：顶部 4 设备状态带 `5s` 轻轮询，短窗（`15m`/`1h`）主图 `6s` 刷新；切换长窗、手动缩放/点击事件聚焦、页面切后台或连续 3 次报错时自动暂停轮询，Live 期间捕获新事件时顶部浮现可关闭的非阻塞告警条；
     - *双向联动触发*：在事件卡片或设备顶栏一键点击「AI 诊断」，携带设备与精准时间窗跳转 `/workspace` 新建会话并预填问题（不自动发送）；工作台选中设备时亦提供轻外链直达 `/monitor`。
  3. **四层渐进披露与短/长窗分层性能策略**：自上而下依次为「4 设备状态带 → 5 格 KPI 摘要 → 7:3 双联同步波形与事件时间线 → 默认折叠的全量 21 项参数与控制/状态字明细表」。短窗（`15m`/`1h`）渲染高清双联同步子图；长窗（`6h`/`24h`/`7d`）消费单次扫表的 `/health`（均值线 + `min..max` 包络带 + `event_buckets` 柱图），点击事件或柱条一键下钻至该时段高清波形。
  4. **后端轻配合（严守 `dcma` 只读与 SDK 解耦红线）**：新增 `GET /api/v1/telemetry/overview`（每台最新 1 行点查 + 15s 短缓存事件计数）与 `events?code_field=all` 单次扫表合并查询；零数据库迁移、零核心 SDK 破坏性改动、零重型新依赖。
- **详细规范与实施计划**：见 [realtime-monitor-spec.md](../architecture/realtime-monitor-spec.md) 与 [realtime-monitor-plan.md](../plans/realtime-monitor-plan.md)。

## ADR-011：v4.0 Agent Harness 工程化升级 — 务实分级取舍、端到端评测、增量检查点与治理闭环
- **背景**：截至 v3.2 收官，TuAgent 已具备可验证的只读诊断引擎、双库隔离、SSE 流式对话、结构化核验归档与实时监控面板，但对照 [agent-harness-walkthrough.md](../architecture/agent-harness-walkthrough.md#尚未实现或尚待验证) 梳理的六个 Harness 工程维度，仍存在若干从“可用全栈产品”迈向“可度量、可自愈、可控成本的企业级 Agent 平台”的关键缺口；同时部分通用 Agent 能力（如设备写入审批、Saga 补偿、DAG 强编排）与当前只读诊断定位存在错配，需明确取舍以防过度设计。
- **决策（三档分级推进，严守既有红线）**：
  1. **P0（必须优先补齐 — 决定可靠性与可迭代性）**：
     - **端到端诊断基准评估框架（Stage J）**：补齐整次诊断链路的固定冻结任务集、工具轨迹评分、证据/引文核验与质量-耗时-成本联合 A/B 回归门禁，支持离线烟测与多模型实机多轮复跑（`pass@1` / `pass^k`），使 Prompt/Skills/模型迭代不再依赖“体感”。
     - **Turn 级增量检查点、崩溃自愈与跨请求幂等（Stage K）**：将当前仅在 run 末尾一次性结算 `messages` 的机制改为每轮工具批次提交后增量落盘 + `run_traces` 心跳/检查点更新；启动时自动对账进程崩溃遗留的 `running` 孤儿记录，支持从最近已完成轮次无缝 `continue`；为 `POST /runs` 与 `POST /continue` 增加 `Idempotency-Key` 跨请求防重，避免断网重试或双击产生重复诊断与重复归档。
  2. **P1（高价值生产强化 — 决定上下文稳定性、成本安全与排障效率）**：
     - **Token 精确窗口预算与分层上下文压缩 + 可验证历史归档检索（Stage L）**：升级 `src/tuagent/context.py` 为包含 `system_prompt` + `tools` Schema 预算、CJK/JSON 感知估算、`ModelUsage.prompt_tokens` 校准与结构化回执折叠的多级压缩器（严守原始 `agent.history` 不被改写以保障 `DiagnosisRecord` 核验）；不引入不可控的“自由聊天长期记忆提炼”，改为新增受 `user_id` 强隔离的只读工具 `search_diagnosis_history` 检索同设备已核验历史归档。
     - **限流、模型弹性退避、有界 SSE 队列与 Token/金额配额（Stage M）**：为模型调用补充 429/5xx 指数退避与可选降级模型；收敛 `RunEvents.queue` 为有界背压队列；引入模型价目表、SDK 单 run Token 硬上限与每用户日/月配额校验（超限返回 `429 QUOTA_EXCEEDED`），并在管理端聚合呈现成本与用量。
     - **Flight Recorder 脱敏回放、请求追踪与服务指标告警（Stage N）**：引入 `X-Request-Id` / W3C `traceparent` 关联与结构化 JSON 日志、LLM 首字延迟（TTFT）埋点、按需开启的脱敏模型请求快照回放（不膨胀常规 `run_traces`），以及管理/内网可采集的 Prometheus `/metrics` 与 `deploy/alerts.yml` 告警规则模板。
  3. **P2（按需演进与真机验收 — 面向多实例扩容与上线验证）**：
     - **多 Worker 扩展抽象、配置级灰度与压测/灾备演练脚本（Stage O）**：抽离 `SessionLockBackend`、`ManualJobQueue`（支持 MySQL 8 `SKIP LOCKED` 租约队列与可选 Redis 适配器）；落地基于配置的 Prompt/模型灰度路由与错误率自动回退；补齐可复现的多用户并发压测脚本、备份恢复演练脚本与 Docker 主机运行态验收清单。
  4. **明确不做 / 暂缓（Out of Scope，防过度设计）**：
     - **设备写入副作用补偿（Saga）与工具级人工审批暂停/恢复（HITL）**：本产品坚持 `dcma` 严格只读红线，当前无任何写设备参数或外部工单工具；仅在架构中保留工具风险分级元信息扩展位，不在无业务工具时编写死代码状态机。
     - **强约束 DAG 步骤依赖调度器与通用撤销（Undo）**：故障排查具有强探索性，下一步工具取决于上一步事件/遥测结果，硬编排 DAG 反而削弱 Pi Agent 循环的自适应能力；现有只读并行批次与规划快照已匹配场景。
     - **重型分布式追踪全家桶（Jaeger/Tempo）与 Kubernetes 灰度基础设施**：当前单仓库 Compose 形态下优先使用 W3C `traceparent` + 结构化日志 + Prometheus `/metrics` + 应用内配置灰度，避免运维负担喧宾夺主。
- **架构红线复核**：`src/tuagent/` 核心包基础依赖仍维持仅 `pydantic>=2,<3`（Token 估算内置零依赖实现并支持注入 `tiktoken` 等外部计数器，不反向依赖 `backend/`）；全部新增表与字段仅落入 `tuagent_app` 业务库并通过 Alembic `0002` 管理，严禁触碰只读 `dcma`。

## ADR-012：v5.0 三角色权限体系与设备级数据隔离（RBAC + Device Scope）
- **背景**：截至 v4.0 收官，平台仅有 `engineer` 与 `admin` 两种角色，公开注册即获得 `engineer` 全设备诊断与报告权限，缺乏面向访客/观察员的只读体验，也无法限制工程师仅访问其负责的设备。同时，由于 TuAgent 是多工具 AI Agent 平台，仅拦截 REST API 或仅在 Prompt 中口头约束无法防止模型在工具调用时越权访问未授权设备或触发高阶诊断流程。
- **决策**：
  1. **三角色模型与最小权限注册**：
     - 扩展 `users.role` 为 `guest`（游客）、`engineer`（工程师）、`admin`（管理员）。
     - 公开注册接口 `POST /api/v1/auth/register` 默认签发 `guest` 角色；后续由管理员在管理后台提权并分配负责设备。
     - 现阶段不引入独立工单表；`diagnosis_records` 仍坚持既有 `user_id` 归属隔离，同时叠加设备范围校验。
  2. **设备级归属关系（业务库增量迁移 `0005`）**：
     - 在业务库新增多对多表 `user_device_assignments (user_id, table_name, assigned_by, created_at)`。
     - **游客 (`guest`)**：可只读查看全部设备遥测数据、事件与统计，可检索全局手册并查询故障码；**严禁**执行故障诊断归档、生成运营报告、上传/管理手册或访问 `/reports`、`/admin`。
     - **工程师 (`engineer`)**：仅可查看并操作其被分配设备的全套功能（监控、数据查询统计、故障码查询、故障诊断归档、运行报告生成及本人私有手册）；未分配任何设备时默认拒绝（Deny-by-default）。
     - **管理员 (`admin`)**：拥有全部设备的全部功能以及用户角色、配额与设备分配管理权限；更新自降权保护条件为 `role != 'admin'`（防止管理员误将自己降为 `guest`）。
  3. **四层纵深防线（严守 SDK 零业务依赖红线）**：
     - **REST & Service 层**：新增统一策略服务 `permission_service.py`；`OverviewSummaryCache` 保持全量缓存并在出缓存后按 `allowed_sources` 切片；会话创建、修改、运行与续跑均实时复验设备权限（防止回收设备权限后通过旧会话绕过）。
     - **Agent 运行时强约束层**：核心 SDK（`src/tuagent/diagnosis/runner.py`）仅新增通用能力开关参数（`allowed_skills`、`enable_diagnosis_record`），不耦合业务角色；Web `AgentFactory` 对 `guest` 移除诊断/报告 Skills 及归档/历史检索工具，并强制 `manual_scope="global"`；对 `engineer` 注入裁剪后的 `device_aliases`，并通过 `registry.wrap_handler(...)` 增加 `configure_tool_guard` 在工具执行前硬校验 `table_name in allowed_sources`（抵御 Prompt 注入越权）。
     - **前端适配层**：`/users/me` 返回角色、能力标识与已分配设备列表；导航轨、推荐卡、监控页、知识库和管理后台按权限呈现，但所有安全裁决均以服务端为准。
- **详细规范与实施计划**：见 [rbac-device-scope-spec.md](../architecture/rbac-device-scope-spec.md) 与 [rbac-device-scope-plan.md](../plans/rbac-device-scope-plan.md)。

## ADR-013：v5.1 Web 内嵌语音唤醒与交互引擎（端侧离线唤醒 + 高性价比可插拔 ASR/TTS）
- **背景**：在中控室巡检或双手占用的工业运维场景中，工程师希望通过说出特定唤醒词直接语音查询设备数据、故障码或触发诊断并听取结论播报。在“Web 端按钮开启 + 唤醒词监听”与“独立桌面守护进程拉起浏览器”两种形态之间，需优先解决核心 Web 语音对话能力、浏览器麦克风/自动播放安全策略以及国内/内网环境的识别精度与成本问题。
- **决策**：
  1. **先落地 Web 内嵌语音交互（桌面伴侣列为后续可选扩展）**：
     - 在工作台与监控页提供显式的「语音待命」开关按钮（用户首次点击一次性完成麦克风授权与 `AudioContext` 解锁，合规规避浏览器自动播放限制），同时提供按住说话/快捷键（`Alt+V`）作为高噪车间兜底。
     - 定义清晰四态状态机：`OFF → STANDBY（端侧监听唤醒词）→ LISTENING（拾音转写与静音自动提交）→ SPEAKING（摘要播报 + 8～10s 连续追问窗 + 随时打断）`。
     - 语音指令最终经由既有 `POST /api/v1/sessions/{id}/runs` 进入 Agent，天然继承 ADR-012 的三角色与设备权限边界。
  2. **效果与性价比最优的语音技术栈（全可插拔、零核心 SDK 污染）**：
     - **端侧 VAD + KWS（唤醒词）**：采用 `@ricky0123/vad-web`（Silero VAD ONNX Web）做本地语音活动检测，配合双策略 `WakeWordDetector` 接口——首选 **`sherpa-onnx` WASM + `sherpa-onnx-kws-zipformer-wenetspeech-3.3M`**（开源免费、3.3M 轻量模型、支持文本配置中文自定义唤醒词如“你好小图”，待命期零音频上传、零云端费用）；在未部署本地 WASM 模型文件时支持自动降级为“VAD 短片段触发关键词校验”，保障零门槛体验。
     - **后端 ASR（语音转文字）**：在 `backend/` 新增 OpenAI `/audio/transcriptions` 兼容协议封装（复用现有 `openai` 客户端，零新增重型 SDK）。**默认推荐硅基流动 SiliconFlow 托管的 `FunAudioLLM/SenseVoiceSmall`**（中文及中英混读故障码识别精度高、响应快，平台提供免费额度且支持商用）；同一协议无缝支持切换阿里云百炼 `paraformer`/`sensevoice` 或内网自托管 `FunASR`/`faster-whisper-server`。
     - **后端 TTS（文字转语音）+ 口播净化器**：新增文本口播净化层，先剔除 Markdown 表格、```` ```chart ```` JSON、代码块与引用链接，对长报告提取核心结论与关键指标（~150 字）再播报，避免逐字念代码与图表 JSON。**高质量默认推荐 SiliconFlow `FunAudioLLM/CosyVoice2-0.5B`**（OpenAI `/audio/speech` 兼容协议，与 ASR 共用一套 Key，按 ~150 字口播摘要计千次问答约 ¥0.2）；**零配置兜底默认自动降级为浏览器原生 `window.speechSynthesis` 中文语音**，未配置语音 Key 也能开箱跑通全链路。
  3. **开发推进顺序**：采用串行递进、按里程碑开启独立会话的策略——先完成 v5.0 权限体系并验证合入，再开启新会话落地 v5.1 Web 语音交互，避免鉴权契约与 `WorkspacePage.tsx` 并发冲突。
- **详细规范与实施计划**：见 [web-voice-interaction-spec.md](../architecture/web-voice-interaction-spec.md) 与 [web-voice-interaction-plan.md](../plans/web-voice-interaction-plan.md)。

## ADR-014：v5.2 实时流式关键词唤醒（WebSocket KWS）、本地极速转写与类小爱全屏边缘唤醒感知
- **背景**：2026-12-08 真实浏览器与麦克风联调暴露出两类制约日常可用的体验瓶颈：
  1. **云端免费 ASR 队列抖动**：SiliconFlow 托管 `FunAudioLLM/SenseVoiceSmall` 在同一本机上实测响应耗时在 `2.3s～12.9s` 间大幅波动，且后端每次请求临时新建 `AsyncOpenAI` 客户端未复用连接池，导致「按住说话」体感忽快忽慢。
  2. **降级待命无法做到“实时唤醒 + 无缝接指令”且频发误报错**：浏览器端未手工编译 `sherpa-onnx` WASM 产物时只能回落“VAD 等停顿 1.1s → 整段上传 HTTP ASR → 等 2～13s 匹配关键词”模式，等待期间麦克风挂起会吞掉后半句指令；同时环境底噪触发低阈值 VAD 上传后返回空串 `""` 或纯标点 `"。"`, `STANDBY` 态仍弹出红色错误提示，且易打爆每分钟 30 次限流；此外唤醒成功后仅有一行 12px 小字状态，用户难以直观感知“已唤醒正在收音”。
- **决策**：
  1. **新增后端 WebSocket 流式 KWS 作为主力实时唤醒通道（无需编译 WASM）**：
     - 浏览器通过 `POST /api/v1/voice/wake/ticket`（JWT 鉴权）换取 30 秒一次性短效票据，再建立 `WS /api/v1/voice/wake/ws?ticket=...` 实时推送 16kHz Int16 PCM 分片（每 ~100ms 一帧）。
     - 后端采用 `sherpa_onnx.KeywordSpotter`（`sherpa-onnx-kws-zipformer-wenetspeech-3.3M`，官方预训练 CPU 模型，无需 Emscripten 编译）逐帧流式解码，说完唤醒词后 **150～300ms 内**即下发唤醒事件，不等待 1.1s 静音，并独立于 `/voice/asr` 限流计数。
     - 形成三级自动降级唤醒链路：`local_wasm`（浏览器本地 WASM）→ `server_ws`（后端流式 KWS，推荐主力）→ `server_asr`（VAD 短句 HTTP ASR 兜底）。
  2. **本地离线极速转写 + 云端连接池双优化**：
     - 提供幂等下载脚本 `backend/scripts/setup_local_voice.py`，将官方 KWS 3.3M 与 SenseVoice INT8 模型拉取至 `storage/voice_models/`（已 `.gitignore`），配合 `LocalSherpaASRProvider` 多线程与启动后台预热，实现恒定 **~200～450ms**、¥0 成本、零排队抖动的本地识别。
     - 云端 `OpenAICompatibleASRProvider` / `TTSProvider` 改为复用持久化 `AsyncOpenAI` 客户端并在应用 lifespan 退出时优雅关闭连接池，消除逐次 TCP/TLS 握手开销。
  3. **待命静默防误报与指令无缝承接**：
     - `STANDBY` 态下空识别、纯标点（如 `。`、`？`）及单字无意义语气词一律静默忽略，**绝不弹出红色错误提示**；唤醒进入 `LISTENING` 后紧接着录制用户指令，转写完成即同步回填输入框并自动提交（支持“取消/算了/没事了”口令撤销，超时未说话则柔和淡出回落待命）。
  4. **类“小爱同学”全屏边缘流光 + 柔光玻璃悬浮岛 + 动态呼吸光球（`VoiceOverlay.tsx`）**：
     - 待命态零视觉打扰；唤醒进入 `LISTENING` 瞬间触发全屏四边流动冷色极光渐变光带（`fixed inset-0 pointer-events-none`）、底部柔光毛玻璃悬浮岛与随麦克风音量实时跳动的动态呼吸光球，并按 `聆听 / 识别与分析 / 播报 / 8 秒追问` 切换光色与律动频率，严格遵守 `prefers-reduced-motion`、不拦截页面操作、在 1280px/390px 零横向溢出。
- **架构红线复核**：`src/tuagent/` 核心 SDK 与只读 `dcma` 零改动；无业务库表结构变更；音频流仅在内存中实时流转不落盘；`frontend/vite.config.ts` 与 `deploy/nginx.conf` 同步补齐 WebSocket Upgrade 代理支持。
- **详细规范与实施计划**：见 [web-voice-interaction-spec.md](../architecture/web-voice-interaction-spec.md#8-v52-实时流式关键词唤醒极速本地推理与全屏唤醒感知stage-v3) 与 [web-voice-interaction-plan.md](../plans/web-voice-interaction-plan.md#stage-v3v52-实时流式唤醒本地极速转写与类小爱全屏唤醒感知)。


### ADR-014 修订 · v5.2.1 单入口语音输入（2026-12-08）

工作台与监控页通过「语音待命」开关接收指令。Alt+V 可从关闭或待命直接开始收音，再按一次提交。回答沿既有会话流显示为文本、表格和图表；语音输入提交后立即恢复待命。唤醒双音是 Web 端唯一声音反馈。

配置指明 `server_ws` 时直接连接后端 KWS。`server_asr` 配置保留浏览器本地 WASM 检测。收音端剥离句首残留的唤醒词，仅听到唤醒词时继续等待指令。后端语音合成作为显式启用的扩展保留，`VOICE_TTS_ENABLED` 默认关闭。[现行交互规范](../architecture/web-voice-interaction-spec.md)

## ADR-015：v5.3 配额与用量管理闭环（管理员可视化配额配置、按日用量明细与个人额度透明化）
- **背景**：v4.0 Harness Stage M 已在后端落库 `user_quotas` 并启用每用户每日默认 50 万 Token 配额拦截（`429 QUOTA_EXCEEDED`），但当时仅完成后端 API（`/users/me/quota`、`/admin/users/{id}/quota`、`/admin/usage/summary`），前端管理后台与个人侧栏均未接入；实机连续测试 4～5 轮完整诊断触发 `QUOTA_EXCEEDED` 时，管理员在 `/admin` 看不到任何配额配置入口，普通用户事前也看不到剩余额度。同时此前 `daily_cost_limit_usd = 0` 表示不限费用而 `daily_token_limit = 0` 却表示禁止运行，零值语义不对称。
- **决策**：
  1. **零迁移统一配额语义**：保持 `user_quotas` 表结构不变；统一 `daily_token_limit = 0` 与 `daily_cost_limit_usd = 0` 均为“关闭该项限额（不限额，对应剩余量返回 `null`）”，`PATCH` 显式传 `null` 则清除个人覆写恢复系统默认；停用用户访问或限制诊断继续由既有 `is_active` 开关与三角色权限体系承担。
  2. **后端批量聚合消除 N+1**：`GET /api/v1/admin/users` 批量查询当页用户的 `user_quotas` 与 UTC 当日 `run_traces` 聚合，随每个 `ManagedUser` 返回 `quota` 摘要并在分页根返回 `quota_defaults`；`GET /api/v1/admin/usage/summary` 左连接 `users` 补充 `username` 与 `display_name`，向后兼容全部既有字段。
  3. **管理后台与个人侧栏前端闭环**：在 `/admin` 用户管理表新增「今日配额 / 并发」列与 `UserQuotaModal` 配置弹窗（支持系统默认 / 不限额 / 自定义档位、费用上限与最大并发），并新增「按日用量与费用明细」卡片；在侧栏账户 Popover 接入 `/users/me/quota` 展示今日额度与进度，在 `QUOTA_EXCEEDED` 报错处给出清晰的重置/提额指引。
- **架构红线复核**：零数据库迁移、零 `src/tuagent/` 核心 SDK 修改、零只读 `dcma` 写入、零新增前后端依赖。
- **详细规范与实施计划**：见 [quota-management-spec.md](../architecture/quota-management-spec.md) 与 [quota-management-plan.md](../plans/quota-management-plan.md)。

## ADR-016：v5.4 诊断引用在线溯源闭环、自研冷白悬停提示与 SZTU/MSPIC 实验室品牌定制
- **背景**：截至 v5.3 收官，实机使用集中暴露出三项体验与品牌呈现缺口：
  1. **诊断引用 `[A5E33839529 · P905]` 点击无法预览原件**：经核对本地磁盘与索引数据库，内置基线索引（`.manual/index/manuals.sqlite3`）中的 `A5E33839529 (02/2023)` 与用户私有上传的 `g120-cu240be-2-0223-en.pdf` 为比特级同一文件（相同 `sha256`：`d6a1e4b9...`），但前端上传弹窗缺少 PDF 元数据自动解析导致手填为 `g120 · 12/2026`；同时后端既未通过 `sha256` 将基线引用桥接到用户可见手册，也未对 `.manual/` 同级基线 PDF 提供受控 Range 预览接口，致使前端仅凭 `document_number` 精确过滤时恒返回空列表。
  2. **原生 `title` 悬停提示样式割裂**：左侧 56px 图标轨与行内纯图标操作按钮全部依赖浏览器原生 `title` 属性，在 Windows 深色/Chromium 环境下弹出黑底方框且延迟约 1 秒，与全站 OKLCH 冷白精密工业风严重违和。
  3. **品牌与实验室归属辨识度不足**：左上角及登录页仍使用通用 `<Cpu />` 芯片占位图标，工作台新对话空态使用通用 `<Sparkles />`，未体现深圳技术大学（SZTU）校徽及 MSPIC 实验室身份。
- **决策**：
  1. **三级优先级在线引用解析 + 上传自动探测（零迁移、严守隔离）**：
     - 后端新增 `GET /api/v1/manuals/resolve`，按「用户可见手册精确元数据 → 基线索引 `sha256` 桥接当前用户可见手册 → 内置基线目录受控原件」三级顺序解析引用，既立即修复既有历史会话中 `[A5E33839529 · P905]` 的原文直达预览，又严格保障私有手册隔离（仅查 `visible(user)`，严禁跨用户借用他人私有 PDF）。
     - 后端新增受 JWT 鉴权保护的 `GET /api/v1/manuals/baseline/{sha256}/file`（仅允许访问 `sha256` 精确存在于基线索引且位于限定基线目录直接子级的 `.pdf`，支持 HTTP Range 206/416 分片加载）。
     - 后端新增 `POST /api/v1/manuals/inspect`（限 `manual:manage_private`），在用户选中 PDF 后读取文件头元数据、前 5 页文本及基线指纹，自动预填文档编号、版次、设备系列、控制单元与固件版本，从源头消除人工误填导致的引用脱节。
  2. **零依赖自研冷白精密 `<Tooltip>` 原语**：
     - 在 `frontend/src/components/primitives/Tooltip.tsx` 打造统一悬停/焦点提示原语，基于 Portal 与视口防溢出翻转定位，采用冷白微蓝表面、发丝边框、`--shadow-popover`、等宽快捷键微胶囊与 140ms 轻过渡；全面替换左侧导航轨及高频纯图标按钮上的原生 `title` 属性（保留 `aria-label` 与键盘无障碍）。
  3. **深圳技术大学（SZTU）校徽与 MSPIC 实验室品牌整合**：
     - 归档校徽原图至 `docs/assets/sztu-logo.png`，由前端引入至 `frontend/src/assets/sztu-logo.png` 与 `frontend/public/sztu-logo.png`（含浏览器 Favicon），替换左上角导航轨与登录页 `<Cpu />` 占位图标（使用冷白微底/透明容器保持深蓝盾形校徽清晰不糊边）。
     - 在工作台「新对话」顶栏与空态 Hero 区自然融入 `SZTU · MSPIC LAB` / `MSPIC` 实验室标识，兼顾学术工业质感与既有角色权限空态文案。
- **架构红线复核**：零数据库迁移、零 `src/tuagent/` 核心 SDK 修改、零只读 `dcma` 写入、零新增前后端第三方依赖。
- **详细规范与实施计划**：见 [ux-citation-branding-spec.md](../architecture/ux-citation-branding-spec.md) 与 [ux-citation-branding-plan.md](../plans/ux-citation-branding-plan.md)。

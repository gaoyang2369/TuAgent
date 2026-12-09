# 项目进度与交接看板（Progress & Handoff）

> **最后更新**：2026-12-09
>
> **当前阶段**：v5.4 Stage U1、U2 已验收。工作台可直接预览引用原页，知识库支持上传前自动预填，桌面与移动端均已验证 SZTU/MSPIC 标识与自定义悬停提示。[实施计划](../plans/ux-citation-branding-plan.md) · [技术规范](../architecture/ux-citation-branding-spec.md) · [ADR-016](../product/product-decisions.md#adr-016v54-诊断引用在线溯源闭环自研冷白悬停提示与-sztumspic-实验室品牌定制)
>
> **上一验收基线**：v5.3 配额与用量管理已按 Q1 → Q2 验收。管理员可配置个人限额并按 UTC 日期核对用量，用户可在账户面板查看本人余额。[实施计划](../plans/quota-management-plan.md) · [验收报告与截图](../evidence/v5.3-quota-management/quota-management-verification.md)
>
> **此前平台验收**：Phase 0～5、UI v2、v3、v3.1 和 **v3.2 Stage H～I 已完成**，监控 P0/P1 功能精修已落地。七天遥测查询与工作台四项修复已验收，核心 149、后端 115、前端 204 项测试及 25 项模拟 E2E 全部通过。上轮监控基准中，真实 dcma 热缓存 overview 10 次最大 96.00ms；四设备 1h all_events 中位数 83.31～91.66ms，但仍有长尾请求超过 100ms，严格逐次延迟目标尚未全部满足。详见 [精修与真实库验收](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md#6-p0p1-精修与真实-dcma-基准2026-12-01) 与 [v3.2 实施计划](../plans/realtime-monitor-plan.md)。
>
> Phase 5 交付时完成了容器配置静态核验和本机真实全栈验收。2026-12-09 已在 Linux Docker 主机验证前后端镜像构建，内网 HTTPS 容器及语音推理已验证，完整用户链路仍待实测。

## 1. 阶段总览

| Phase | 目标 | 状态 | 关键产出 | 验收证据 |
|---|---|---|---|---|
| 前置 | 核心诊断 SDK 与 CLI | ✅ 已完成 | `src/tuagent/`、核心离线回归 | 145 项核心测试（含 v3.1 Stage F 新增 6 项） |
| Phase 0 | Monorepo 规范与架构契约 | ✅ 已完成 | `AGENTS.md`、六类文档、DDL/API | [Phase 0](../evidence/web-platform/phase-0/phase-0-verification.md) |
| Phase 1 | 鉴权、业务库迁移与隔离 | ✅ 已完成 | FastAPI、ORM、JWT、RBAC | [Phase 1](../evidence/web-platform/phase-1/phase-1-verification.md) |
| Phase 2 | SSE、运行控制与归档 | ✅ 已完成 | 会话、abort/continue、诊断与 Trace | [Phase 2](../evidence/web-platform/phase-2/phase-2-verification.md) |
| Phase 3 | PDF 异步知识库与只读遥测 | ✅ 已完成 | 上传、索引、Range、series/events/health | [Phase 3](../evidence/web-platform/phase-3/phase-3-verification.md) |
| Phase 4 | React 三栏工作台及管理页 | ✅ 已完成 | 工作台、知识库、报告库、管理员 | [Phase 4](../evidence/web-platform/phase-4/phase-4-verification.md) |
| Phase 5 | 部署配置、安全复查与展示收尾 | ✅ 已完成 | Docker/Compose/Nginx、真实验收脚本、README/展示资料 | [终期验收](../evidence/web-platform/phase-5/phase-5-final-acceptance.md) |
| UI v2 | 前端精密极简风重构与实时分析盘活 | ✅ Stage 1～4 全部收官 | OKLCH Token、自研原语、实时证据解析、登录/导航/二级页、实时检查器与快捷命令；[实施计划](../plans/frontend-redesign-plan.md) | [Stage 1](../evidence/ui-v2-redesign/stage-1/frontend-redesign-stage-1.md)、[Stage 2](../evidence/ui-v2-redesign/stage-2/frontend-redesign-stage-2.md)、[Stage 3](../evidence/ui-v2-redesign/stage-3/frontend-redesign-stage-3.md)、[Stage 4](../evidence/ui-v2-redesign/stage-4/frontend-redesign-stage-4.md) |
| v3 升级 | 思考分流、规划面板、报告图表与全栈瘦身 | ✅ Stage A～E（本轮回归验收） | [ADR-008](../product/product-decisions.md)、[v3 技术规范](../architecture/product-v3-upgrade-spec.md)、[v3 实施计划](../plans/product-v3-upgrade-plan.md) | [Stage A 验收](../evidence/v3-upgrade/product-v3-stage-a-verification.md)、[Stage B 验收](../evidence/v3-upgrade/product-v3-stage-b-verification.md)、[Stage C 验收](../evidence/v3-upgrade/product-v3-stage-c-verification.md)、[Stage D 验收](../evidence/v3-upgrade/product-v3-stage-d-verification.md)、[v3 完整验收](../evidence/v3-upgrade/product-v3-upgrade-verification.md) |
| v3.1 精修 | 去模拟自白、去防御性文案、参数/截断与规划图表修复 | ✅ Stage F～G 已完成 | [ADR-009](../product/product-decisions.md)、[v3.1 技术规范](../architecture/product-v3-1-refinement-spec.md)、[v3.1 实施计划](../plans/product-v3-1-refinement-plan.md) | [Stage F 验收](../evidence/v3.1-refinement/product-v3-1-stage-f-verification.md)、[v3.1 完整验收](../evidence/v3.1-refinement/product-v3-1-refinement-verification.md) |
| v3.2 实时监控 | 独立 `/monitor` 监控页、四维触发条件、双联波形与工作台联动 | ✅ Stage H～I 已完成 | [ADR-010](../product/product-decisions.md)、[实时监控技术规范](../architecture/realtime-monitor-spec.md)、[实时监控实施计划](../plans/realtime-monitor-plan.md) | [Stage H 验收](../evidence/v3.2-realtime-monitor/realtime-monitor-stage-h-verification.md)、[Stage I 验收与截图](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md) |
| v4.0 Harness | 端到端评估、Turn 检查点/幂等、Token 预算、限流配额、回放指标与多 Worker 抽象 | ✅ Stage J～N 已收官（Stage O 按需暂缓） | [ADR-011](../product/product-decisions.md)、[Harness 技术规范](../architecture/harness-engineering-spec.md)、[Harness 实施计划](../plans/harness-engineering-plan.md) | [Stage J 验收](../evidence/v4.0-harness/harness-stage-j-verification.md)、[Stage K 验收](../evidence/v4.0-harness/harness-stage-k-verification.md)、[Stage L 验收](../evidence/v4.0-harness/harness-stage-l-verification.md)、[Stage M 验收](../evidence/v4.0-harness/harness-stage-m-verification.md)、[Stage N 验收](../evidence/v4.0-harness/harness-stage-n-verification.md) |
| v5.0 权限治理 | 游客/工程师/管理员三角色、公开注册默认游客、设备级数据隔离与 Agent 工具/Skill 运行时硬拦截 | ✅ P1～P3 已验收 | [ADR-012](../product/product-decisions.md)、[v5.0 权限技术规范](../architecture/rbac-device-scope-spec.md)、[v5.0 实施计划](../plans/rbac-device-scope-plan.md) | [分阶段验收](../evidence/v5.0-rbac/rbac-device-scope-verification.md) |
| v5.1 语音交互 | Web 内嵌语音待命开关、端侧唤醒词、OpenAI 兼容高性价比 ASR/TTS、口播净化与连续追问 | ✅ Stage V1、V2 与 V2.1 已验收 | [ADR-013](../product/product-decisions.md)、[v5.1 语音技术规范](../architecture/web-voice-interaction-spec.md)、[v5.1 实施计划](../plans/web-voice-interaction-plan.md) | [语音验收](../evidence/v5.1-web-voice/web-voice-interaction-verification.md) |
| v5.2 实时唤醒与光效 | 后端 WebSocket 流式 KWS（3.3M）、本地 SenseVoice INT8 极速转写、待命防误报与类小爱全屏边缘光效 | ✅ V3.1、V3.2 已验收 | [ADR-014](../product/product-decisions.md)、[语音规范第 8 节](../architecture/web-voice-interaction-spec.md#8-v52-实时流式关键词唤醒极速本地推理与全屏唤醒感知stage-v3)、[Stage V3 计划](../plans/web-voice-interaction-plan.md#stage-v3v52-实时流式唤醒本地极速转写与类小爱全屏唤醒感知) | [实时唤醒验收与截图](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#stage-v32) |
| v5.2.1 单入口语音输入 | 唤醒前缀剥离、待命直连、文本答复 | ✅ 已验收 | [ADR-014 修订](../product/product-decisions.md) | [验收与截图](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#v521-单入口语音输入) |
| v5.3 配额与用量管理 | 统一配额零值语义、管理后台配额弹窗与按日用量明细、个人额度展示 | ✅ Q1、Q2 已验收 | [ADR-015](../product/product-decisions.md)、[配额技术规范](../architecture/quota-management-spec.md)、[配额实施计划](../plans/quota-management-plan.md) | [Q1、Q2 验收](../evidence/v5.3-quota-management/quota-management-verification.md) |
| v5.4 溯源预览、提示美化与实验室定制 | 手册引用三级解析/基线 Range 预览与上传元数据自动探测、自研冷白 `<Tooltip>`、SZTU 校徽与 MSPIC 标识 | ✅ U1、U2 已验收 | [ADR-016](../product/product-decisions.md)、[v5.4 技术规范](../architecture/ux-citation-branding-spec.md)、[v5.4 实施计划](../plans/ux-citation-branding-plan.md)、[SZTU 校徽](../assets/sztu-logo.png) | [U1、U2 验收与截图](../evidence/v5.4-ux-citation-branding/ux-citation-branding-verification.md) |

## 2. 最近完成项

- **2026-12-09 · 内网 HTTPS 上线**。前端只发布到内网 IP 的 8443 端口。前后端均 healthy，验证了匹配 IP 的证书链、首页与业务库健康接口 HTTP 200、唤醒 WebSocket 升级 101 和匿名连接关闭 4401。重建启用 sherpa-onnx 的 CPU 后端后，本地唤醒与转写均完成静音样本推理。Windows 端仍需导入根证书并实测麦克风。[部署与证书续期](../architecture/deployment.md#内网-https-与-windows-麦克风)

- **2026-12-09 · Docker 前端构建下载超时**。前端构建支持通过 `NPM_REGISTRY` 选择 npm 源并缓存依赖包。使用 npmmirror 成功安装 395 个包，完整 Compose 构建生成前后端镜像。前端 typecheck、lint、build 与部署配置检查均通过。[部署手册](../architecture/deployment.md)

- **2026-12-08 · 新增简历与 Agent 实习面试学习文档**。在 [`docs/interview-guide/`](../interview-guide/README.md) 新建 6 篇面向 Agent 开发实习求职的系统化实现说明与面试准备指南，覆盖项目亮点分级与简历模板、自研 Agent 运行时与反幻觉核验、混合检索与条款级证据门控、Harness 工程闭环、四层纵深权限治理及实时流式语音与工作台前端工程，所有源码引用链接已核验通过。

- **2026-12-08 · Linux Docker 部署与迁移指南精简重写**。重构 [部署与迁移指南](../architecture/deployment.md)，合并重复章节，以“同机已有业务 MySQL 迁移”为主线梳理源码传输、`.env.docker` 最小配置、数据卷一键导入、常见排障（宿主机 MySQL 连接/防火墙、浏览器 HTTPS 麦克风）与全新服务器差异步骤。

- **2026-12-08 · Linux Docker 部署**。后端镜像支持可选的 CPU 本地语音依赖，Compose 支持唤醒与转写配置。默认和本地语音两组配置均通过 Compose 解析，后端 179 项测试通过。Linux 容器运行态待服务器验证。[部署手册](../architecture/deployment.md)

- **2026-12-08 · v5.4 Stage U2 前端**。工作台按权威版次打开基线原件，上传表单在自动预填时保留手工编辑。已接入冷白悬停提示、SZTU 校徽和 MSPIC 标识。核心 186、后端 179、前端 268、Chromium 44 项通过。[桌面与移动端验收截图](../evidence/v5.4-ux-citation-branding/ux-citation-branding-verification.md#stage-u2-前端--2026-12-08)

- **2026-12-08 · v5.4 Stage U1 后端**。三级引用解析、基线 PDF 分片下载与上传前元数据探测已通过回归。本机 G120 原件命中 `A5E33839529`、`02/2023`，共 942 页。[U1 后端验收](../evidence/v5.4-ux-citation-branding/ux-citation-branding-verification.md)

- **2026-12-08 · v5.4 溯源预览、悬停提示美化与实验室定制规划冻结**。实证定位 `[A5E33839529 · P905]` 无法预览根因（基线 `.manual/g120-cu240be-2-0223-en.pdf` 与用户上传 PDF 同 SHA-256，但手填文档号失配且缺少基线受控预览与上传自动探测），归档深圳技术大学校徽至 `docs/assets/sztu-logo.png`，写入 [ADR-016](../product/product-decisions.md)、[v5.4 技术规范](../architecture/ux-citation-branding-spec.md)、[API 契约增量](../architecture/api-contract.md#7-pdf-手册上传与知识库接口manuals) 与 [Stage U1～U2 实施计划](../plans/ux-citation-branding-plan.md)。

- **2026-12-08 · v5.3 配额与用量管理**。统一 Token 与金额零值语义，以两次批量查询取得当页用户的配额和当日用量。管理端支持配置与恢复默认，工作台超限时保留请求 ID 和重置时间。[验收记录](../evidence/v5.3-quota-management/quota-management-verification.md)

- **2026-12-08 · v5.3 配额与用量管理闭环规划冻结**。定位实机 `QUOTA_EXCEEDED` 原因（默认每日 50 万 Token 上限与管理端未接入 Stage M 配额接口），写入 [ADR-015](../product/product-decisions.md)、[配额技术规范](../architecture/quota-management-spec.md)、[API 契约](../architecture/api-contract.md) 与 [Stage Q1～Q2 实施计划](../plans/quota-management-plan.md)。

- **2026-12-08 · v5.2.1**。监控页与工作台共用待命开关和 Alt+V。识别完成即恢复待命，分析期间按原有会话方式显示回答。真实 Chromium 通过 Vite 代理连接本地 KWS/SenseVoice，连续唤醒指令提交为「查询设备电压。」。核心 186、后端 172、Vitest 260、Chromium 39 项通过。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#v521-单入口语音输入)

- **2026-12-08 · v5.2 实时唤醒**。按 V3.1 → V3.2 完成短效票据、流式 KWS、SenseVoice 预热、浏览器断线降级与工作台/监控页全屏反馈。真实 Chromium 经 Vite 代理、本地 KWS 及 SenseVoice，将合成语音「查询设备电压」转写并提交到工作台。核心 186、后端 168、Vitest 261、Chromium 39 项通过。现场麦克风的误唤醒率与响应延迟仍待采样。[验收记录与启用方法](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#stage-v32)

- **2026-12-08 · v5.2 实机语音诊断与 Stage V3 规划冻结**。完成实机浏览器复测与根因定位（SiliconFlow 免费队列 2.3～12.9s 波动且客户端未复用连接池；非流式降级待命吞后半句指令且环境音空串/纯标点触发红字报错与限流；唤醒态视觉感知偏弱），写入 [ADR-014](../product/product-decisions.md)、[语音规范第 8 节](../architecture/web-voice-interaction-spec.md#8-v52-实时流式关键词唤醒极速本地推理与全屏唤醒感知stage-v3)、[API 契约](../architecture/api-contract.md) 与 [Stage V3 实施计划](../plans/web-voice-interaction-plan.md#stage-v3v52-实时流式唤醒本地极速转写与类小爱全屏唤醒感知)。

- **2026-12-08 · 浏览器语音反馈**。转写时显示“识别中…”，手动空转写提示检查麦克风。待命未命中时短暂显示听到的内容。前端 241 项单测通过，包含弱声输入、电平归零、字幕过期以及迟到响应的回归。[验收记录](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#浏览器语音反馈)

- **2026-12-08 · v5.1.1 实机语音联调修复**。真实 SenseVoice INT8 已在本机 CPU 上转写官方中文样本。44.1/48 kHz 重采样、手动录音停顿、短噪声过滤、首按提前松手及待命错误恢复均有回归。核心 186、后端 165、前端 232、Chromium 36 项通过。[V2.1 验收](../evidence/v5.1-web-voice/web-voice-interaction-verification.md#stage-v21--2026-12-08)

- **2026-12-08 · 验收证据归档**。Web 平台 Phase 0～5、UI v2 和 v3～v5.1 各专项的验收报告与截图已按实施计划归档。[验证证据索引](../evidence/README.md)

- **2026-12-08 · v5.1 Web 语音 V1、V2**。工作台支持唤醒词与按住说话，监控页保留所选设备发起查询；完成态回答经净化后播报。核心 186、后端 149、前端 218、Chromium 35 项通过。[语音验收与截图](../evidence/v5.1-web-voice/web-voice-interaction-verification.md)

- **2026-12-08 · 权限治理 Stage P3**。前端按账号权限显示导航、工作台建议、监控和手册操作，管理员可全量替换工程师负责设备。 [验收记录](../evidence/v5.0-rbac/rbac-device-scope-verification.md)

- **2026-12-08 · 权限治理 Stage P2**。Agent 按权限装配工具、Skill、设备别名和手册索引，工具执行前校验设备范围。 [验收记录](../evidence/v5.0-rbac/rbac-stage-p2-verification.md)

- **2026-12-08 · 权限治理 Stage P1**。公开注册默认游客，设备分配、归档归属和手册范围已接入 REST 服务。 [验收记录](../evidence/v5.0-rbac/rbac-stage-p1-verification.md)

- **2026-12-08 · v5.0 权限治理与 v5.1 Web 语音交互规划冻结**。完成 [ADR-012](../product/product-decisions.md) 与 [ADR-013](../product/product-decisions.md) 选型决策，并输出四份规范与实施计划：[v5.0 权限技术规范](../architecture/rbac-device-scope-spec.md)、[v5.0 实施计划](../plans/rbac-device-scope-plan.md)（Stage P1～P3）及 [v5.1 语音技术规范](../architecture/web-voice-interaction-spec.md)、[v5.1 实施计划](../plans/web-voice-interaction-plan.md)（Stage V1～V2）。明确公开注册默认 `guest`、工程师按 `user_device_assignments` 强隔离负责设备（含 Agent 工具/Skill 裁剪与参数硬拦截）；语音首期聚焦 Web 内嵌模式，选定端侧 Silero VAD + 可插拔 `sherpa-onnx` WASM 唤醒词、SiliconFlow `SenseVoiceSmall`（免费兼容 OpenAI ASR）+ `CosyVoice2-0.5B`（配口播净化器与浏览器 `speechSynthesis` 零配置兜底）。确立先 v5.0 后 v5.1 的串行递进、分 Session 实施路线。

- **2026-12-08 · Stage N 运行可观测性**。业务库修订 `0004` 保存请求与 Trace ID。Trace 按轮记录 TTFT、模型耗时和分片数，可选 gzip 回放仅归属人和管理员可读。`/api/v1/metrics` 支持独立抓取令牌或管理员 JWT。[Stage N 验收记录](../evidence/v4.0-harness/harness-stage-n-verification.md)

- **2026-12-07 · Stage M 运行治理**。模型退避遵守 Retry-After、取消与截止时间。业务库修订 `0003` 支持按用户覆盖配额，在轮次检查点累计估算费用。慢连接、幂等重放、运行中配额及管理员权限检查已通过。[Stage M 验收记录](../evidence/v4.0-harness/harness-stage-m-verification.md)

- **2026-12-07 · Stage L 窗口预算与历史检索**。SDK 使用每轮实际输入用量校准模型投影；达到单 Run 配额时，待调用工具获得配对的跳过回执，检查点与 Trace 保留本轮用量。Web 检索通过已认证用户 ID 查询业务归档，返回设备显示名、北京时间与历史参考标注。详见 [Stage L 验收记录](../evidence/v4.0-harness/harness-stage-l-verification.md)。

- **2026-12-07 · Stage K 检查点与幂等重放**。SDK 每轮等待已配对消息的持久化；取消或超时会先补齐工具回执。业务库迁移至 `0002` 后，消息、会话与 Trace 用量、核验归档按轮提交。已用第二轮提交后的 SQLite 快照验证启动对账、续跑与同键重放。详见 [Stage K 验收记录](../evidence/v4.0-harness/harness-stage-k-verification.md)。

- **2026-12-07 · Stage J 端到端诊断基准**。冻结 20 道任务（dev 11、holdout 9）、遥测快照和手册条目。离线烟测通过 20/20，三份故障归档均获接受；错源、数值、引文、图表与 A/B 退化拦截已纳入核心回归。live 多轮入口已实现，本轮仅用本地替身核对多轮及费用口径。详见 [Stage J 验收记录](../evidence/v4.0-harness/harness-stage-j-verification.md)。

- **2026-12-07 · v4.0 Agent Harness 工程化升级调研与架构冻结**：结合源码基线与 [agent-harness-walkthrough.md](../architecture/agent-harness-walkthrough.md) 六大工程缺口，完成 [ADR-011](../product/product-decisions.md) 取舍决策、[v4.0 Harness 技术规范](../architecture/harness-engineering-spec.md) 与 [Stage J～O 实施计划及 Codex 执行指令](../plans/harness-engineering-plan.md)。明确 P0 优先落地端到端诊断评估基准（Stage J）与 Turn 级增量检查点/崩溃自愈/幂等键（Stage K），P1 落地 Token 精确预算与只读历史归档检索（Stage L）、限流/退避/金额配额（Stage M）与 Flight Recorder/指标告警（Stage N），P2 落地多 Worker 抽象/配置灰度/压测灾备（Stage O）；同时明确将设备写入补偿/HITL 审批、DAG 强编排与重型全链路 OTel 集群划为非目标，严守只读 `dcma` 与核心 SDK 零重依赖红线。

- **2026-12-07 · 工作台交互与历史分页精修**。侧栏改名支持显式保存或取消，焦点移出表单时放弃修改，提交失败保留输入。推荐卡按所选设备生成问题，仅在自动识别时跨设备查找活跃故障或报警。已完成的规划显示失败步骤数，历史分页计数与采样查询均采用 25 秒预算。本轮核心 150 项、前端 Vitest 205 项全部通过，Ruff、TypeScript、ESLint 与生产构建通过。

- **2026-12-07 · 七天健康统计**。采样查询预算 25 秒，套接字读取预算 28 秒。长窗在同一只读快照内确认时间戳宽度一致后，使用原始时间戳与行 ID 排序。前导零混排时保留数值排序。MySQL 3024 单独归类为 `query_timeout`，历史与实时回执共用错误文案。仅询问触发次数或事件明细时，Agent 提示直接使用 `find_code_events`。
- **工作台与监控**。工作台及快捷新建进入可输入的草稿。首发才创建会话并启动诊断，监控预填继续等待手动发送。侧栏按北京时间分组，支持行内改名、重置与归档。四张推荐卡结合目标设备和活跃故障或报警，输入框最高 160px。小于 1360px 时展开规划自动收起侧栏，监控卡标题和徽标顶端对齐，空触发 KPI 与知识库内置手册提示已更新。
- **验证**。真实 dcma 的七天并发只读抽测覆盖 201,599 点，健康统计 12.26 秒，事件查询 5.52 秒。核心与后端 Ruff、TypeScript、ESLint、生产构建均通过。浏览器使用模拟 API，验证草稿聚焦与首发、卡片布局、会话操作和面板切换。详见[七天查询与工作台回归记录](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md#七天查询与工作台回归)。

- **2026-12-02 · 源码学习文档**：新增[诊断产品 Harness 六个工程问题详解](../architecture/agent-harness-walkthrough.md)，以 F30002 取证、核验和归档串联工具调用、上下文、规划恢复、检索盲测、Trace 与部署边界。复跑核心 147 项及后端会话/规划事件测试 22 项通过；文中盲测与真实全栈数据引用既有记录。

- **v3.2 P0/P1 精修**：MySQL 增加可走现有时间索引的等价字面量范围，保留数值过滤、前导零和重复时间戳排序；最新单点使用向后扩展窗口，overview 复用 600 秒元数据缓存。5/6/15 秒轮询改为请求结束后计时，慢响应不再被定时器反复取消；切预设只刷新 series，保留主图和 health/events。自定义支持 1～6 项及紧凑双列滚动浮层，图表仅底部显示时间、首图显示水平事件徽章；已降采样短窗事件定位重新拉取前后 120 秒高清范围，运行时长单位与设备编号细节同步修复。
- 新增核心 2、后端 1、前端 4 项回归及桌面/移动 2 项 E2E；五张截图已刷新并检查，无页面横向溢出。真实库只读基准包含连接/事务启动时间及全部样本；现有 `uq_sim_timestamp` 命中 `range`，一次 5368.70ms 事件请求的连接/事务启动耗时 5336.46ms。未改依赖、环境配置、数据库表结构或向 dcma 写入；性能长尾保留为待复验项。

- **v3.2 Stage I 完成**：新增 `/monitor` 冷白精密监控面板，四设备卡、五格 KPI、四组信号预设、自定义选择、短窗双联同步波形与 10px 运行色带、故障/报警标线及持续阴影、长窗均值/峰谷包络和事件柱下钻、21 项折叠明细。延续事件不伪造左边界触发，原始缺测与无效值留空，跨日长窗显示日期刻度。
- 统一 Context 共享 `overview`（监控页 5s、其他页面 15s）与左轨红/琥珀徽点；短窗数据 6s 轮询，AbortController 隔离过期请求。长窗、缩放/聚焦、页面隐藏、连续 3 次失败暂停 Live；恢复实时清缩放并立即拉新。新触发横幅按指纹去重，不通知初载历史。监控页新建诊断会话并预填/聚焦工作台，消费路由 state 后清空、不自动发送；设备胶囊可返回对应监控页。
- 本轮仅修改 `frontend/` 与相关 `docs/`，零新增依赖；既有 ReportChart 回归保持通过。前端 **187** 项单测（原有 160 + 新增 27）、**22** 项模拟 E2E（原有 19 + 新增 3），核心 **145** 与后端 **114** 项均通过；1280 / 1050 / 700 / 390px 检查无横向溢出。桌面、移动与 7 天趋势截图及实测命令见 [Stage I 验收](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md)。

- **v3.2 Stage H 完成**：新增 JWT 鉴权的 `/telemetry/overview`，同一只读事务点查四台设备快照，输出完整 18 数值字段与控制字/状态字/运行时长，严格过滤无效值并换算；新增在线三态、活跃故障/报警及按数据源实例/窗口隔离的 15 秒摘要缓存。缓存合并并发读取、返回深副本，失败不缓存且不回退过期值。
- `events?code_field=all` 使用一次前驱点查和一次双字段范围扫描，复用两个 SDK `_EventScan`，保留完整边界与重复时间戳冲突语义；合并列表倒序并带 `code_field`，单字段接口保持兼容。核心 **145**、后端 **114**（原有 81 + 新增 33）项与两端 Ruff 全通过。仅修改 `backend/` 与相关文档，无依赖、模型/迁移、核心 SDK 或前端变更；测试使用离线遥测与临时业务 SQLite，真实 `dcma` 延迟指标尚未实测。详见 [Stage H 验证记录](../evidence/v3.2-realtime-monitor/realtime-monitor-stage-h-verification.md)。

- **v3.2 实时监控与告警可视化面板规划冻结**：结合 `dcma` 只读库 31 字段元数据、实测事件链路与现行冷白精密界面，完成 [ADR-010](../product/product-decisions.md)、[实时监控技术规范](../architecture/realtime-monitor-spec.md)、[API 契约增量](../architecture/api-contract.md) 与 [Stage H～I 实施计划](../plans/realtime-monitor-plan.md)，明确独立 `/monitor` 路由、四维触发条件、双联同步波形与故障/报警 `markLine`/`markArea` 标注、短/长窗分层下钻、轻量 `/overview` + `events?code_field=all` 接口及与 `/workspace` 的双向联动闭环。

- **v3.1 终期收尾完成**：净化元数据 `value_conventions`、开发描述与遥测设备名称，保留原始证据核验链条；补齐规划 ID 去空白、事件桶 label 说明与中文相邻设备标识替换。前端修复输入对齐、全失败步骤文案、柱图零基线/空序列、环图单位/副标题、引用剪贴板降级、大小写设备名与图表围栏空白。
- 移除 v2 旧快照/波形/时间线/Trace 组件与专属测试、旧 Trace API、单数手册解析和 89 条死 CSS 规则；保留有效权限与手册跨页测试。真实验收脚本适配当前 UI；补齐 Docker 时限配置、忽略规则，刷新三份说明文档。指定临时目录已可恢复地移出仓库，E2E 再生成产物亦已清出。
- 终期验证：核心 **145**、后端 **81**、前端 **160**、模拟 E2E **19** 全通过；两端 Ruff、部署静态核验、TypeScript、ESLint 和构建通过。前端用例数量下降来自旧功能测试移除；无依赖、数据库迁移或私有环境配置变更。详见 [收尾验收与清理记录](../evidence/v3.1-refinement/product-v3-1-final-cleanup-verification.md)。

- **v3.1 Stage G 完成**：回执按序配对、中断运行内联归位、规划按工具事件展开与完成态收敛、失败重试合并、错误汉化；停止保留正文、意外 EOF 不取消服务端运行、新提问强制吸底。图表支持可选空值、合法 hex 回退、温度单位归一、同轴单位补齐、自适应 Y 轴及参考线范围、零环图空态与引用/缩进图表围栏。
- 引用支持 p/P/p./P.，在线手册优先 ready、多版次可切换；完成设备菜单复位、1000px 断点/平滑收起/滚动、860px 输入区、筛选防抖与上传复位、重命名焦点/空白拦截、结算状态清理、快捷新建清搜索、设备显示名复制/日期导出与剪贴板降级。`ToolState` 已独立抽离，当时旧快照/波形组件保持未挂载，现已在终期整理中移除。
- Stage G 验证：**核心 145、后端 78、前端 199 项测试与 19 项模拟 E2E 全通过**，两端 Ruff、TypeScript、ESLint、生产构建通过。仅修改 `frontend/` 与文档，无新增 npm 依赖，无 SDK/后端/数据库/环境文件修改。详见 [v3.1 完整验证记录](../evidence/v3.1-refinement/product-v3-1-refinement-verification.md)。

- **v3.1 Stage F 完成**：修复健康汇总整秒桶宽、紧凑事件桶与四核心趋势信号选择；全量请求信号统计保留，7 天默认 8 信号、201,600 点回执为 **13,769 字节**，无截断。补齐时间窗参数互斥说明、整值浮点桶宽兼容，以及规划空白文本/唯一 ID/整数 ID 校验。
- Web 工具净化仅改 `ToolOutput.content`，保留原始 `details`、设备与版本主键、引用及手册适用状态；在手册路由之后包装，单/多索引取证至归档链路均通过，错源、数值和引文篡改仍被拒绝。Prompt/四份 Skills 去重并采用专业中文报告，Markdown 支持设备别名、中文适用状态和 h / min / s 时长。
- Stage F 验证：**核心 145、后端 78 项测试及根目录/后端 Ruff 全通过**；无新依赖，无数据库模型、迁移、遥测写操作、前端或环境文件变更。验证使用离线遥测/模型和临时索引、业务 SQLite，未进行真实模型或生产数据库联调。详见 [Stage F 验收](../evidence/v3.1-refinement/product-v3-1-stage-f-verification.md)。

- **v3.1 实机复审与精修规划冻结**：结合真实大模型实机会话（`d62baeec`）3 项批注与全量代码复审，完成 [ADR-009](../product/product-decisions.md)、[v3.1 技术规范](../architecture/product-v3-1-refinement-spec.md) 与 [v3.1 实施计划](../plans/product-v3-1-refinement-plan.md)（Stage F～G），覆盖屏蔽模拟数据身份、消除防御性免责文案、修复 `summarize_telemetry` 参数冲突与 `health` 16 KB 截断、以及规划面板/ECharts/P1 交互缺陷全收口。

- **v3 Stage E 完成**：停止按钮全程可用，立即中断 SSE/结算读取并按 run_id 通知后端；卸载/SPA 切页/切会话复用同一取消控制，迟到的 run_id 仍能取消。修复停止按钮变为提交按钮导致意外重启的问题；滚动仅在距底部 <80px 时跟随，并去除与流式更新冲突的平滑滚动。
- 会话重命名支持 Esc/取消且从最新标题打开，重置清空规划/引用/错误等临时状态；四页主搜索统一 250ms 防抖并同步回到第一页；原生确认替换为可取消、防重复、失败可重试的 ConfirmModal；快捷新建刷新侧栏、引用复制可见反馈、全局 ErrorBoundary 已接入。Trace 改为服务端按会话分页，保留翻页读取旧记录而不再循环扫描全量历史。
- Stage E 验证：**核心 139、后端 73、前端 177 项测试及 14 项模拟 Chromium E2E 全通过**；全仓/后端 Ruff、前端 typecheck/lint/build 均通过。未新增依赖，未改 SDK/后端/环境配置；本轮未访问真实模型或数据库。完整范围、命令、发现与后续复验清单见 [v3 完整验收](../evidence/v3-upgrade/product-v3-upgrade-verification.md)。

- **v3 Stage D 前端完成**：新增受控 `chart` JSON 解析器与环图、柱图、单/双轴趋势图，提供精确悬停值、十字准星、图例切换与警戒参考线；拒绝额外配置键、脚本/HTML、非法颜色及不一致轴/数据。保留原始数值与空桶，不插值。Chart 一次初始化，Markdown 稳定渲染器保证后续流式正文不会重建已完成图表；未闭合围栏显示骨架，异常 JSON 安全降级。
- 工作台与报告库 Markdown 入口复用图表和按需引用预览；最终助手回答提供复制（可见反馈 1.5 秒）与 UTF-8 Markdown 下载，保留原始图表声明与引用，失败提示可见。
- Stage D 验证：`typecheck` / `lint` / `test` / `build` 全通过，**154 项 Vitest、12 项模拟 Chromium E2E**（排除 real FastAPI）；检查 1280/390px 图表截图、真实画布悬停/图例切换、剪贴板、下载与引用预览。零新增依赖，SDK/后端/环境文件未改，详见 [Stage D 验收](../evidence/v3-upgrade/product-v3-stage-d-verification.md)。

- **v3 Stage C 前端完成**：主对话仅显示用户与每次运行最终回答，工具轮次文本实时迁入规划面板；历史按运行还原完整规划，成功 `update_plan` 回执优先，旧记录降级为中文工具步骤。面板默认收起、开始分析自动展开、结束后 1000ms 收起；当前运行手动开关优先，结算回读可恢复遗漏的 SSE 规划。
- 工作台下线旧分析/波形/原文 Tab、实时遥测、常驻诊断证据与 Trace；输入仅保留目标设备。设备显示名覆盖报告、历史正文、会话标题、快捷命令及溯源短签，API/复制引用保留原始标识。手册引用与站内 PDF 链接按需弹窗，缺省版次存在歧义时提示核验。
- Stage C 验证：`typecheck` / `lint` / `test` / `build` 全通过，**118 项 Vitest、11 项模拟 Chromium E2E**（排除 real FastAPI）；1280/390px 工作台截图已检查，旧二级页面响应式回归保留。零新增依赖，SDK/后端/环境文件未改；不含正文 ECharts 与真实模型联调。详见 [Stage C 验收](../evidence/v3-upgrade/product-v3-stage-c-verification.md)。

- **v3 Stage B 后端完成**：统一 4 台设备显示名与 DEV 编号，设备描述不再提示故障；元数据按数据源实例及表名/版本缓存 600 秒，支持并发合并读取、过期重读及返回副本。新建会话默认 `none` / `null` / `all`，保留历史会话与 PATCH 行为。AgentFactory 注入设备别名、当前 `Asia/Shanghai` 时间与默认查询/报告窗口纪律，运行时长默认限制为 180 秒。
- 成功的 `update_plan` 完整回执校验后紧随 `tool_end` 推送 `plan_update`，保留既有 SSE 事件和递增序号；Trace 的可选 `session_id` 在 Service 层用户隔离查询上过滤，列表、总数与 Token 汇总口径一致，管理员也不跨用户访问私有记录。后端增加 `tzdata` 依赖以保证 Windows 可解析命名时区；新增 `AGENT_MAX_RUN_SECONDS` 配置示例。
- Stage B 验证：后端 `.venv\Scripts\pytest -v` **73 项全部通过**（原有 44 + 新增 29），后端 `.venv\Scripts\ruff check .` 与根目录 `ruff check .` 均通过。数据库模型/迁移、核心 SDK、前端及根依赖未改动；测试使用临时业务 SQLite 与离线遥测/模型替身，未访问真实业务库或模型服务。API 契约已同步，详见 [Stage B 验收](../evidence/v3-upgrade/product-v3-stage-b-verification.md)。

- **v3 Stage A 核心 SDK 完成**：新增严格模型的串行 `update_plan` 工具；工厂新增可选设备别名、附加系统提示与规划工具开关，既有参数默认值及 `TableName` 保持兼容。健康汇总复用事件状态机，改为一次全窗流式扫描与至多两次共享前驱查询；新增 12～32 个自适应趋势/事件桶，保留原始统计精度，优先裁剪图表细节。补齐健康均值窗口引用、毫秒级 ISO 时间匹配与派生指标容差；六章节报告及其余 Skills/系统 Prompt 统一规划、显示名、默认窗和工具轮次纪律。
- Stage A 验证：`python -m unittest discover -s tests -v` **139 项全部通过**（原有 125 + 新增 14），`ruff check .` 通过；100 组混合窗口与重构前实现的 **900 项对比全部一致**。默认新增工具使数量由 9 变为 10，仅相应更新该旧断言，其他原有校验断言保留。未修改 `backend/`、`frontend/`、根依赖或环境文件；未进行 Web/真实模型联调。详见 [Stage A 验收](../evidence/v3-upgrade/product-v3-stage-a-verification.md)。

- **v3 产品体验与核心流程重构规划冻结**：基于实机 7 项产品批注与全栈源码深挖，完成 [ADR-008](../product/product-decisions.md) 决策记录、[v3 技术规范](../architecture/product-v3-upgrade-spec.md) 与 [v3 实施计划](../plans/product-v3-upgrade-plan.md)（Stage A～E），涵盖思考过程与最终回答分流、右侧自动显隐规划面板、下线实时遥测/时间窗/手册范围胶囊、4 台设备抽象命名、6 章节运行报告模板 + ECharts 交互图表及 8 项性能与交互修复。

- Stage 4 实机问题修复：CommandPalette 的打开/清理增加幂等守卫，原生 close 事件仅在 dialog 实际关闭时同步外部状态，避免 StrictMode 重放 effect 后被过期事件自动关闭。仅修改一个组件并新增一项回归测试，覆盖异步过期事件、输入可用及外部 dialog.close()；五项验证全部通过，现为 **94 项 Vitest、11 项 E2E**（排除 real FastAPI）。详见 [Stage 4 验收补记](../evidence/ui-v2-redesign/stage-4/frontend-redesign-stage-4.md#strictmode-实机问题修复补记2026-12-01)。
- UI v2 Stage 4：零/未知故障与告警采用中性徽章；北京时间区间合并日期、保留原串 title；数组参数显示前两项及总数。波形时间窗按归档 > 会话 > 工具推断回退，包括显式设备源配「不限时间」的场景；采样胶囊与首图间距增大。
- 新增原生 dialog 命令面板与导航轨入口：Ctrl+K / ⌘K、即时多关键词过滤、上下键/Enter 执行、Esc/遮罩关闭与焦点恢复；支持按角色导航、新建会话和打开时拉取第一页最近会话，加载/执行失败可见，执行中防重复触发。
- Stage 4 验证：typecheck / lint / test / build / E2E 全部通过，**93 项 Vitest（原有 76 + 新增 17）、11 项 E2E（原有 10 + 新增 1，排除 real FastAPI）**；仅按新需求更新旧「不限时间不借用推断窗口」断言。记录及桌面/移动截图见 [Stage 4 验收](../evidence/ui-v2-redesign/stage-4/frontend-redesign-stage-4.md)。后端、SDK、API 契约与 npm 依赖均未改动。

- UI v2 Stage 3：移除工作台大顶栏与上下文 Portal，改为 48px 会话顶栏、240px 可折叠列表、3 枚输入区微胶囊、居中正文与折叠工具步骤；接入可拖拽检查器（340～640px、默认 420px、持久化宽度）。
- 实时检查器整合「分析 / 波形 / 原文」；分析同时展示正式归档、健康/事件/手册快照、当前步骤及折叠 Trace；波形使用归档 > 显式会话 > 推断上下文，信号选择收进浮层；Markdown 表格与可复制溯源短签、Trace/PDF 自研 Select 已接入。
- Stage 3 验证：五项命令全部退出 0，**76 项 Vitest（原有 60 + 新增 16）、10 项 E2E（原有 8 + 新增 2，排除 real FastAPI）**。验证自动展开、手动折叠优先、新归档展开、会话切换复位、未归档普通问答快照、推断波形、PDF Range 与 1280/390px 无横向溢出；既有 700px 二级页回归保持通过。记录见 [Stage 3 验收](../evidence/ui-v2-redesign/stage-3/frontend-redesign-stage-3.md)。
- 同步修复所有原生 dialog 居中与报告摘要三行截断；后端、SDK、API、package.json/锁文件无改动，零新增依赖。

- UI v2 Stage 2：精密点阵居中登录卡片与密码显隐；桌面 56px 图标轨、移动 52px 导航；头像 Popover 显示账户/统计，一步退出；知识库、报告库、管理后台 56px 页头、自研 Select、报告语义色条与等宽故障码。
- 原语兼容修补：Popover 挂载到最近 dialog，Select 隐藏域支持原生 FormData，ActionMenu 使用仅依赖 open 的 effect 保持重渲染焦点；冷白 Token 应用到基础控件与二级页，移动表格容器内横向滚动。
- Stage 2 验证：五项要求命令全部退出 0，**60 项单测（保留原有 56 + 新增 4）、8 项 E2E（保留原有 5 + 新增 3，排除 real FastAPI）**。1280 / 700 / 390px 宽度无页面横向溢出；工作台源文件、后端、SDK、API 和依赖未改。记录与截图见 [Stage 2 验收](../evidence/ui-v2-redesign/stage-2/frontend-redesign-stage-2.md)。
- UI v2 Stage 1：完整 OKLCH 语义令牌、兼容旧变量、`@layer base` 与原生 select 单箭头；新增 Popover / Select / ActionMenu / ResizablePane / ProseTable，尚未接入业务页面。
- `extractLiveEvidence` 按运行与调用 ID 配对回执，提取健康/事件/手册快照、归一化步骤及 `inferredTelemetry: { tableName, window }`；完整历史回执优先，截断 SSE 安全降级，同一运行同设备可借用相邻时间窗。
- Stage 1 验证：typecheck / lint / test / build 全部通过，前端 **56 项单测（原有 23 + 新增 33）**；5 项现有页面 Chromium 回归与原语独立浏览器交互检查通过。未修改后端、SDK、API 契约、页面布局或 npm 依赖。证据及截图见 [Stage 1 验收](../evidence/ui-v2-redesign/stage-1/frontend-redesign-stage-1.md)。
- 容器配置已具备独立业务 MySQL、外部只读 dcma、文件持久卷、非 root 后端、单 worker、启动迁移与健康检查。Nginx 配置 SSE 无缓冲、Range、大 PDF 上传、SPA 和安全响应头；20 个后端配置字段静态核对通过。
- CORS 暴露 `Content-Disposition` 并拒绝通配符。36 个业务操作中 4 个公开、32 个需要鉴权，3 个管理员操作额外验证 RBAC；既有 IDOR、密码/Token、上传与隔离回归通过。
- 全仓验证：核心 125、后端 44、前端 23 项测试通过；全仓/后端 Ruff、TypeScript、ESLint、Vite 构建通过。全仓 Ruff 使用 0.15.21，后端使用 0.17.6。
- 真实 Chromium 链路完成：注册登录 → 真实模拟遥测（51 点、1 个故障标记）→ PDF 异步建库/206 Range → 真实模型 SSE（7 轮、11 个工具、1351 文本分片）→ 19 条消息、1 份诊断和 completed Trace。
- 本地 JWT 和模型密钥现已配置；未修改任何环境文件。此次模型返回的累计用量为 155,203 Token，已写入验收记录。
- 临时测试账号及全部外键关联数据已清零，私有 PDF/索引与临时日志已清理，8000/4173 无监听。两张脱敏高清截图位于 `docs/assets/`。
- 根 README 保留 CLI/Python SDK，新增全栈架构、两种启动方式与文档导航；已输出部署手册、简历亮点、面试问答和两分钟演示步骤。

## 3. 再次启动与演示

1. 本地从 `backend/` 使用 `uvicorn app.main:create_app --factory` 启动，另从 `frontend/` 使用 `npm run dev`。部署 v5.0 前先对目标应用业务库运行 `alembic upgrade head`，确认修订为 `0005`，再由管理员为已有工程师分配设备。启用金额限额前须为运行模型配置 `MODEL_PRICING_JSON`。本轮仅迁移临时测试库。
2. Docker 从 `.env.docker.example` 创建私有配置，按 [部署手册](../architecture/deployment.md) 填写参数；自托管业务库默认 `COMPOSE_PROFILES=mysql`，外部业务库清空此值。首启自动迁移，当前只允许一个实例与一个 ASGI worker。
3. 原演示账号和测试手册已删除，复演应新建账号，由管理员授予工程师角色并分配设备，再上传正式且版本适配的手册并选有故障的模拟窗口。截图中的合成 PDF 不是厂家手册，不能作为现场处置依据。
4. 真实验收复现：先构建前端并安装 Playwright Chromium，再执行 `backend/.venv/Scripts/python.exe deploy/live_acceptance.py --run`。它会真实创建临时数据并调用已配置模型，用量并非免费；退出时按精确账号与受限路径清理。
5. 模型、遥测、业务库连接仍分别配置。不要将 Web 依赖引入核心，也不要向 dcma 写业务表。

## 4. 已知限制与下一步

- **v5.0 P1～P3 已验收**。现有工程师升级后从空设备范围开始，由管理员在后台分配。历史会话与回放的兼容策略见 [P2 验收](../evidence/v5.0-rbac/rbac-stage-p2-verification.md)。
- **v5.1.1 V2.1 已验收**。真实设备麦克风、工业噪声下的唤醒命中率、回声与云服务延迟仍待现场复测。配置 Key 与放置本地模型的方法见 [语音规范](../architecture/web-voice-interaction-spec.md#6-v51-启用与本地唤醒模型部署)。
- **v4.0 Harness Stage J～N 已收官，Stage O（P2）按需暂缓**。当前运行指标为单 Worker 进程内统计，重启后重新累计。Stage M 的并发与速率限制采用单 Worker 内存状态，日配额使用业务库检查点。Stage L 的真实模型窗口估算误差仍待实测。若未来需多 Worker 横向扩容或灰度演练，可按 [Harness 实施计划](../plans/harness-engineering-plan.md) 直接启动 Stage O。
- **v3.2 真实库常态性能已验证，长尾仍需收敛**：热缓存 overview 最大 96.00ms，四设备 1h all_events 中位数均低于 100ms，但部分请求超过阈值，最大 5368.70ms（其中连接/事务启动 5336.46ms）。尚不能宣称逐次 `<100ms`；后续复验连接启动抖动、数据库负载、长窗及持续采集下的端到端表现。本轮浏览器使用模拟 API，数据库基准直接调用 MySQLTelemetrySource，只读访问 dcma，未调用真实模型。
- **v3.1 Stage F～G 与终期收尾已验收**：后续可在真实模型环境复验六章节报告、图表与工程措辞。真实验收脚本已适配现有界面，本轮按要求仅执行模拟 E2E，没有调用真实模型。
- **v3 本轮回归验收完成，下一步为真实环境复验**：三种真实模型场景（未选设备澄清、近一周六章节图表报告、默认最近一小时排查）本轮未执行。图表只校验声明结构，数据来源真实性仍依赖核心工具证据与报告规程；本次浏览器验收使用离线契约数据，不能据此宣称真实模型始终遵守输出纪律。
- UI v2 已收官；v3 工作台采用单一规划面板，旧快照/波形/工具时间线/Trace 瀑布图及专属测试已移除。未知统计值仍不得补零，不能把工具快照误作正式归档。历史会话默认收起，手动开关优先且新运行复位；归档事件不再强制展开。<=1000px 面板纵向排列。命令面板仍仅加载最近会话第一页，其他原生模态框打开时不抢占 Ctrl+K 焦点。
- **Docker 运行态后续验证**。已验证 Nginx 配置、HTTPS、业务库健康和语音 WebSocket 握手。仍待验证 SSE 实时到达、认证后的 PDF Range、卷写入和重启持久性。
- 内网生产入口已启用 TLS，后续需备份恢复演练及容量与长期稳定性验证。跨域时仅允许明确 origin。
- 后台任务和锁为进程内状态；异常中断任务通过 rebuild 恢复，不具备分布式队列语义，不能直接多 worker 扩容。
- 真实验收覆盖规则索引与合成小 PDF；真实厂家大 PDF、在线向量构建及多用户负载尚未执行本轮验收。
- ECharts 分包约 620 kB（gzip 210 kB，包含环图、MarkArea 与 AxisPointer），有非阻塞构建提示；监控页面懒加载分包约 30 kB。Trace 服务端保留 `session_id` 过滤及同范围汇总；旧前端 Trace API 包装与瀑布图已移除，工作台不再查询 Trace 列表。
- 文档中的结果区分模拟数据、工具回执和现场事实；证据引用一致性不等于真实设备因果结论已被验证。

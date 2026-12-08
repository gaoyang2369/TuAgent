# 前端样式、布局与实时分析体验优化实施计划（v2 UI Redesign）

> **关联技术方案**：[前端样式、布局与实时分析体验重构技术方案](../architecture/frontend-redesign-spec.md)
>
> **关联决策记录**：[ADR-007](../product/product-decisions.md#adr-007前端精密工业极简风重构自研原语与实时证据投影)
>
> **执行策略**：纯前端改造，原定 Stage 1～3，加上收官精修 Stage 4，共 **4 个独立可验证、可回滚的原子阶段**。每完成一个阶段先跑通 `typecheck + lint + test + build` 并做人工/浏览器审查，审查通过后再进入下一阶段。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage 1** | 设计令牌体系与自研基础组件库 | `styles.css`（OKLCH Token + `@layer`）、`components/primitives/*`、工具解析纯逻辑 `lib/liveEvidence.ts` 及单测 | ✅ 已完成，2026-12-01 |
| **Stage 2** | 登录页、极简导航壳层与二级管理页瘦身 | `LoginPage.tsx`、`AppLayout.tsx`、`ManualsPage.tsx`、`ReportsPage.tsx`、`AdminPage.tsx` | ✅ 已完成，2026-12-01 |
| **Stage 3** | 工作台空间重构与右侧「实时分析检查器」盘活 | `WorkspacePage.tsx`、`SessionContext.tsx`、`ToolCallTimeline.tsx`、`Markdown.tsx`、`TelemetryChartPanel.tsx`、`DiagnosisEvidencePanel.tsx`、`LiveAnalysisPanel.tsx` | ✅ 已完成，2026-12-01 |
| **Stage 4** | 视觉细节抛光与快捷命令面板 | `LiveAnalysisPanel.tsx`、`liveEvidence.ts`、`TelemetryChartPanel.tsx`、`AppLayout.tsx`、`CommandPalette.tsx`、样式及测试 | ✅ 已完成，2026-12-01 |

---

## Stage 1：设计令牌体系、自研原子组件与实时证据解析内核

### 1.1 目标
在不破坏现有页面渲染和全部 23 项单测的前提下，先把地基打牢：
1. 重构 CSS Token 与层级基础，彻底修复全站 `<select>` 双下拉箭头 Bug。
2. 构建高质感、零第三方组件库依赖的自研原语组件。
3. 实现并单测覆盖前端实时工具投影引擎（`liveEvidence.ts`），为 Stage 3 盘活右侧面板提供可靠数据内核。

### 1.2 任务拆解
- [x] **CSS Token 与 `@layer base` 整理**（[styles.css](file:///d:/Project/Idea/TuAgent/frontend/src/styles.css)）：
  - 在文件顶部建立完整 OKLCH 冷白精密风 Design Tokens（`--bg-*`、`--border-*`、`--text-*`、`--accent*`、`--status-*`、`--radius-*`、`--shadow-*`）。
  - 将全局元素重置（`button`、`input`、`select`、`table`、`h1~h4` 等）收拢进 `@layer base`，彻底消除与 `@import "tailwindcss"` 的样式冲突。
  - 修复原生 `<select>` 双箭头问题（`-webkit-appearance: none; appearance: none; background-size: 14px;`），并补充 `.sr-only` 工具类与 `tabular-nums` 等宽数字规范。
- [x] **自研原语组件**（新建 `frontend/src/components/primitives/`）：
  - `Popover.tsx`：锚点定位浮层（点击外部关闭、`Escape` 关闭、视口防溢出、平滑进入过渡）。
  - `Select.tsx`：自研精密下拉选择器（单箭头、键盘导航 `ArrowUp/ArrowDown/Enter/Escape`、支持 `aria-label`、`size="sm" | "md"`、`disabled`）。
  - `ActionMenu.tsx`：基于 `Popover` 的 `···` 溢出菜单（支持图标、分割线、`danger` 危险项高亮）。
  - `ResizablePane.tsx`：基于 Pointer Events 的可拖拽左右分栏器（`1px` 隐形分隔线 + Hover 钴蓝高亮 + 双击复位 + `localStorage` 宽度记忆）。
  - `ProseTable.tsx`：Markdown 表格横向滚动与粘性表头容器，附带长溯源引用串（`sim_*/g120_sim_v1/...`）的短徽章折叠展示。
  - `index.ts`：统一导出。
- [x] **实时证据与遥测上下文推断引擎**（新建 `frontend/src/lib/liveEvidence.ts`）：
  - 导出工具中文显示名映射（`toolDisplayName`）。
  - 导出 `extractLiveEvidence(messages, liveTools)`：
    - 从 `session.messages`（`tool_calls_json` + `tool_result` 的 `details_json` / `content`）及 SSE 实时 `liveTools` 中防御性提取：
      1. `inferredTelemetry: { tableName, window } | null`（从遥测工具参数自动推断设备源与时间窗；以本阶段实际导出接口为准）
      2. `healthSnapshot`（来自 `summarize_device_health`：运行/停机/故障占比、新故障/告警次数、关键信号统计）
      3. `eventSnapshots`（来自 `find_code_events`：故障/告警检索结果与触发次数）
      4. `manualHits`（来自 `lookup_drive_code` / `search_manual`：文档号、版次、页码与摘录片段）
      5. `steps`（统一归一化后的实时与历史工具步骤状态、耗时与可读摘要）
- [x] **补充单元测试**：
  - `frontend/src/lib/__tests__/liveEvidence.test.ts`：覆盖健康快照提取、事件提取、设备源/时间窗自动推断、异常/截断 JSON 防御性降级。
  - `frontend/src/components/primitives/__tests__/primitives.test.tsx`：覆盖 `Select` 选择与键盘交互、`ActionMenu` 展开与点击、`Popover` 外部关闭。

### 1.3 Stage 1 验收标准
- `npm run typecheck`、`npm run lint`、`npm test`、`npm run build` 全部零错误通过。
- 原有 23 项单测 100% 通过，新增单测全部通过。
- 现有页面在浏览器中打开不回归，且全站原生 `<select>` 双箭头问题已修复。
- 遵循 `AGENTS.md` 完成原子 Git 提交（如 `feat(frontend): 建立精密极简风设计令牌、自研原语与实时证据解析层`）。

2026-12-01 Stage 1 验收完成：四项命令全部通过，56 项单测（原有 23 + 新增 33）、5 项现有页面浏览器回归通过；独立原语检查覆盖选择/菜单/浮层/拖拽与单箭头计算样式。记录见 [Stage 1 验证证据](../evidence/ui-v2-redesign/stage-1/frontend-redesign-stage-1.md)。

---

## Stage 2：登录页、极简导航壳层与二级页面瘦身

### 2.1 目标
大幅消减全站冗余文字，释放桌面端宝贵的空间，确立全站统一的冷白精密工业视觉秩序。

### 2.2 任务拆解
- [x] **极简居中登录页**（[LoginPage.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/pages/LoginPage.tsx)）：
  - 废除 50/50 蓝白双栏与大段营销宣传语，改为精密点阵画布 + 中央 `380px` 精致卡片，增加密码可见性切换按钮；按 Stage 2 任务要求保留完整字段标签及原有登录/注册按钮名称，不将必要操作文案计入宣传文案压缩目标。
- [x] **56px 极简图标导航轨**（[AppLayout.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/components/AppLayout.tsx)）：
  - 左侧导航收窄至 `56px`，保留 `.sr-only` 文本与 Hover Tooltip（兼容既有 `AppNavigation` 测试）。
  - 底部头像点击以 `Popover` 呈现账户信息、会话/归档统计；按 Stage 2 任务要求将退出登录独立置于头像下方，一步直达。移动端为 `52px` 顶部单行导航。
- [x] **二级页面瘦身**（[ManualsPage.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/pages/ManualsPage.tsx)、[ReportsPage.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/pages/ReportsPage.tsx)、[AdminPage.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/pages/AdminPage.tsx)）：
  - 将 `103px` `.page-header` 统一瘦身为 `56px` 单行紧凑顶栏，删除英文眉标、长副标题与知识库页 `.info-strip` 宣传条。
  - 筛选栏全部切换为 Stage 1 自研 `<Select>`；报告卡片新增左侧语义状态色条与等宽故障码胶囊。
- [x] **Stage 1 原语微调**：Popover portal 优先挂载至锚点所在 dialog；Select 增加 `className`、`name` 与隐藏表单域；ActionMenu 仅打开时聚焦首项，避免重渲染抢焦点。
- [x] **冷白 Token 与窄屏表格**：全站底色及基础控件、徽章、二级页卡片使用语义令牌；二级页表格在容器内横向滚动，保持文件名与数值可读。
- [x] **回归与证据**：原有 56 项单测及 5 项模拟契约 E2E 保持通过，新增 4 项原语单测与 3 项 Stage 2 E2E，归档桌面/移动截图。

### 2.3 Stage 2 验收标准
- `typecheck / lint / test / build` 全部通过。
- 实机浏览器验收 `/login`、`/manuals`、`/reports` 页面：视觉留白克制、零冗余宣传文字、零双箭头、窄屏适配正常。
- 原子提交 Git。

2026-12-01 Stage 2 验收完成：按顺序执行 typecheck / lint / test / build / E2E（排除 real FastAPI），均退出 0；**60 项单测、8 项 Chromium E2E** 通过。检查 1280×800、700×844、390×844 视口，工作台内部结构与既有 E2E 选择器均未修改。详见 [Stage 2 验证证据](../evidence/ui-v2-redesign/stage-2/frontend-redesign-stage-2.md)。当时 Stage 3 尚待执行；本次完成情况见下文。

---

## Stage 3：工作台空间重构、对话降噪与右侧「实时分析检查器」盘活

### 3.1 目标
彻底解决工作台四栏挤压、对话按钮繁琐、表格断字、以及对话过程中右侧“证据分析”完全空白的核心痛点。

### 3.2 任务拆解
- [x] **工作台布局与顶栏重构**（[WorkspacePage.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/pages/WorkspacePage.tsx)）：
  - 移除 `/workspace` 的 `103px` 顶栏，直接采用 `48px` 会话顶栏。
  - 会话列表支持一键折叠；删除侧栏底部常驻上下文 Portal 与冗余说明文案。
  - 会话顶栏 5 个图标按钮收敛为 2 个入口：`ActionMenu`（`···` 收纳重命名/重置/归档）+ 右侧检查器显隐开关（带实时状态提示点）。
  - 引入 `<ResizablePane>` 支持拖拽调整对话区与右侧检查器比例；空白会话默认收起右侧面板。
- [x] **上下文微胶囊栏**（重构 [SessionContext.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/components/SessionContext.tsx)）：
  - 改造为输入框正上方的单行 3 胶囊栏（设备源 / 时间窗 / 手册范围），通过 `Popover` 按需展开配置。
- [x] **对话流与工具调用降噪**（[ToolCallTimeline.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/components/ToolCallTimeline.tsx)、[Markdown.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/components/Markdown.tsx)）：
  - 用户消息改为右对齐轻气泡，助手消息去掉重复角色头采用杂志流排版。
  - 同轮多工具调用收敛为紧凑可展开步骤组（保留 `historyTools` 导出与单测兼容）；Markdown 表格接入 `<ProseTable>` 根治断字。
- [x] **右侧「实时分析与证据检查器」**（新增 `LiveAnalysisPanel.tsx`，联动 [DiagnosisEvidencePanel.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/components/DiagnosisEvidencePanel.tsx)、[TelemetryChartPanel.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/components/TelemetryChartPanel.tsx)、[TraceWaterfallPanel.tsx](file:///d:/Project/Idea/TuAgent/frontend/src/components/TraceWaterfallPanel.tsx)）：
  - Tab 精简整合为 `分析` / `波形` / `原文`（Trace 瀑布作为「分析」底部可展开执行链路区块）。
  - 对话流式进行中与普通问答后，右侧「分析」即时展示工具执行进度、设备健康快照卡、事件检索卡与手册命中卡，不再空白。
  - 「波形」Tab 接入 `inferred: { tableName, window }`，即使未手动选设备源也能自动渲染对应遥测曲线；信号选择 19 项复选框收纳为紧凑多选浮层。

### 3.3 Stage 3 验收标准
- `typecheck / lint / test / build` 全部通过（含新增交互与实时投影测试）。
- 内置浏览器实机验证：
  - `1280×800` 下会话侧栏默认收起，对话列宽度 ≥ `620px`（展开面板）或 ≥ `820px`（收起面板）；正文居中限制 `max-width: 780px`，Markdown 表格无英文字段断字。
  - 点开历史会话及发起新对话时，右侧「分析」实时展示健康指标/事件/工具步骤，「波形」自动识别设备源并加载曲线。
- 验收截图归档至 `docs/evidence/`，同步更新 `docs/progress/current-status.md` 并完成 Git 提交。

- [x] 补齐全站 Select：Trace 历史运行、PDF 缩放、归档切换使用自研 Select；上下文通过 Popover 配置，源码无原生 select。
- [x] Stage 2 审阅修补：dialog 使用 margin: auto 居中；报告摘要三行截断。
- [x] 单测、E2E 与截图留档：76 项 Vitest、10 项模拟契约 E2E（排除 real FastAPI）通过；五项命令均退出 0。

2026-12-01 Stage 3 验收完成。1280×800 下默认 803px 对话列 + 420px 检查器，收起检查器后对话列 1224px；390×844 下纵向检查器无横向溢出。原有 60 项单测保持通过，新增 16 项；E2E 保留原有 8 项覆盖并按微胶囊/分析 Tab 新交互调整选择器，新增 2 项。截图、自动显隐策略及验证范围见 [Stage 3 验收记录](../evidence/ui-v2-redesign/stage-3/frontend-redesign-stage-3.md)。命令面板在后续 Stage 4 交付。

## Stage 4：细节抛光与快捷命令面板

- [x] 健康快照零/未知触发数使用中性徽章；时间区间紧凑显示并保留 title 原值；数组参数摘要汉化且保留项数。
- [x] 波形时间窗按归档 > 会话 > 推断回退，支持显式设备源配不限时间；调整采样点胶囊下方间距。
- [x] 零新增依赖的原生 dialog CommandPalette；Ctrl+K / ⌘K 与搜索按钮、关键词过滤、键盘执行、按角色导航、新建会话与最近会话切换。
- [x] 模态关闭/焦点恢复、失败反馈及重复触发防护；93 项单测和 11 项 E2E 全部通过，五项命令退出 0。
- [x] 更新进度看板及 [Stage 4 验收记录](../evidence/ui-v2-redesign/stage-4/frontend-redesign-stage-4.md)，附桌面/移动命令面板截图。

2026-12-01 UI v2 Stage 1～4 全部收官；未修改后端、SDK、API 契约或 npm 依赖。

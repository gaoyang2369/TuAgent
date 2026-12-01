# 前端样式、布局与实时分析体验重构技术方案（v2 Swiss Industrial Minimalism）

> **状态**：已确认（产品决策见 [ADR-007](../product/product-decisions.md#adr-007前端精密工业极简风重构自研原语与实时证据投影)）
>
> **目标范围**：纯前端 `frontend/` 改造；**不修改后端 REST/SSE 契约**，**不修改 `src/tuagent/` 核心 SDK**，**不引入重型第三方 UI 组件库**（如 Ant Design / MUI / Chakra）。

---

## 1. 背景与现状问题诊断（基于实机页面审计）

通过对 `http://127.0.0.1:5173/` 全链路页面的实测与源码分析，当前前端存在 4 类影响日常使用效率的核心问题：

1. **文字信息密度过高，宣传与解释性文案干扰操作**：
   - 登录页（`LoginPage.tsx`）仅需 2 个输入框和 1 个主按钮，却在双栏结构中堆叠了超过 120 字的营销标语、眉标、心电图装饰块与功能标签。
   - 顶栏 `.page-header` 常驻 `103px` 高度，包含英文大写眉标（`DIAGNOSTIC WORKBENCH` 等）与副标题；各处散布低价值微字提示（侧栏底部文案、表单保存提示、知识库蓝底 `info-strip`、输入框底部免责提示等）。
2. **工作台四栏死锁，核心对话区极度狭窄**：
   - `1280×800` 视口下：全局导航 `202px` + 会话侧栏 `230px` + **中间对话区仅剩 `446px`** + 右侧证据栏 `402px`。
   - 点开会话后默认 `contextOpen = true`，通过 Portal 将 6 项“诊断上下文”表单常驻塞入 `230px` 会话栏下半部，引发双嵌套滚动条与底部内容裁切。
   - 窄对话区导致 Markdown 多列表格严重挤压，英文字段（如 `fault_code`、`alarm_code`）断字折成 3 行。
3. **对话区按钮繁琐，且存在全局 `<select>` 双箭头样式缺陷**：
   - 对话顶栏右侧一字排开 5 个权重一致的纯图标按钮，将高频视图切换与重置/归档等高危操作混放。
   - 每个工具调用在聊天流中独占一行卡片，多轮工具调用极易刷屏；展开后直接输出原始大段 JSON。
   - `styles.css` 中原生 `<select>` 自定义箭头与浏览器原生箭头叠加，全站下拉框出现双箭头（`▼ ⌄`）。
4. **右侧“证据与分析”在对话过程中完全空白（3 个代码根因）**：
   - `DiagnosisEvidencePanel` 仅在 Agent 调用 `submit_diagnosis_record` 且生成 `diagnosis_record` 事件后才渲染；普通问询和流式推理期间全程停留在空白状态。
   - `TelemetryChartPanel` 仅读取 `diagnosis?.table_name || session.default_source`；当上下文默认为“由问题指定设备”时，即使 Agent 已查询 `sim_normal`，波形页仍提示空上下文。
   - SSE 已下发 `assistant_tool_calls`、`tool_start`、`tool_end` 且 `session.messages` 已保存完整 `tool_result.details_json`，但未向右侧面板实时投影。

---

## 2. 视觉美学定位与 Design Tokens

### 2.1 设计基调：**高质感冷白精密风（Swiss Industrial Minimalism · Light）**

参考 Linear Light、Claude Artifacts 与现代精密工业仪器（Braun / Swiss SCADA）原则：
- **静默画布（Quiet Canvas）**：以极浅微灰白作为底板，纯白作为交互浮卡，依靠 `1px` 精细发丝边框与留白建立层次，去除厚重投影、大面积渐变与多余装饰。
- **语义着墨（Intentional Color）**：基础 UI 保持高度克制的冷灰单色，彩色**仅用于主行动按钮与设备遥测状态**（钴蓝=主操作/激活、青绿=运行正常/已就绪、琥珀=告警/进行中、工业红=故障/危险操作）。
- **工程数据可读性**：所有数值、时间戳、Token 数、耗时、故障码（`F30002` / `A07910`）强制使用等宽数字 `font-variant-numeric: tabular-nums`。

### 2.2 CSS 架构与 OKLCH 语义色板

为避免与 Tailwind CSS v4（`@import "tailwindcss"`）产生层叠冲突，基础重置必须收敛到 `@layer base`，所有颜色、间距、圆角、字号统一使用 CSS Custom Properties 定义：

```css
:root {
  /* 表面层级（冷白精密灰阶，OKLCH 保证视觉明度均匀） */
  --bg-canvas: oklch(0.985 0.003 255);      /* #F9FAFC 页面底布 */
  --bg-surface: oklch(1 0 0);               /* #FFFFFF 核心阅读区 / 卡片 */
  --bg-subtle: oklch(0.968 0.005 255);      /* #F3F5F9 侧栏 / 输入底 / 表头 */
  --bg-hover: oklch(0.948 0.008 255);       /* #ECEFF5 交互悬停 */
  --bg-active: oklch(0.945 0.025 258);      /* #EBF1FE 激活高亮底 */

  /* 发丝边框 */
  --border-subtle: oklch(0.922 0.008 255);  /* #E5E9F0 常规分割线 */
  --border-strong: oklch(0.855 0.012 255);  /* #CFD6E3 控件边框 */

  /* 文本层级 */
  --text-primary: oklch(0.22 0.02 258);     /* #182234 正文/标题 */
  --text-secondary: oklch(0.45 0.02 256);   /* #526075 次要说明 */
  --text-muted: oklch(0.60 0.018 255);      /* #7D8B9F 辅助元信息 */

  /* 语义强调色 */
  --accent: oklch(0.52 0.19 260);           /* #2563EB 精密钴蓝 */
  --accent-hover: oklch(0.46 0.19 260);     /* #1D4ED8 */
  --accent-soft: oklch(0.95 0.028 258);     /* #EEF4FF */

  --status-ok: oklch(0.52 0.13 162);        /* #0F8A64 正常/成功 */
  --status-ok-bg: oklch(0.96 0.025 162);
  --status-warn: oklch(0.62 0.14 75);       /* #B4690E 告警/进行中 */
  --status-warn-bg: oklch(0.97 0.03 82);
  --status-fault: oklch(0.55 0.19 25);      /* #C93636 故障/错误 */
  --status-fault-bg: oklch(0.96 0.025 25);

  /* 圆角与阴影（克制、锐利） */
  --radius-xs: 5px;
  --radius-sm: 7px;
  --radius-md: 10px;
  --radius-lg: 14px;
  --radius-pill: 999px;

  --shadow-xs: 0 1px 2px oklch(0.2 0.03 260 / 0.04);
  --shadow-sm: 0 2px 8px oklch(0.2 0.03 260 / 0.06);
  --shadow-popover: 0 10px 30px -6px oklch(0.18 0.03 260 / 0.12),
                    0 0 0 1px var(--border-subtle);

  /* 排版 */
  --font-sans: "Inter", "Segoe UI", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif;
  --font-mono: "JetBrains Mono", "Cascadia Code", Consolas, monospace;
}
```

### 2.3 字体与密度规范
- **全面删除全大写装饰性英文 eyebrow**（`DIAGNOSTIC WORKBENCH`、`MANUAL KNOWLEDGE BASE`、`DIAGNOSIS ARCHIVE`、`INDUSTRIAL INTELLIGENCE` 等）。
- 正文对话 `14.5px / 1.75` 行高，桌面端居中约束最佳阅读宽度 `max-width: 780px`（当右侧面板收起时自然舒展）。
- 所有控制区按钮与胶囊高度统一为 `32px`（紧凑）与 `38px`（主表单），图标统一 `15px–16px`、线宽 `1.75`。

---

## 3. 自研轻量原语组件架构（无重型 UI 库）

维持当前极简依赖（React 19 + Vite 7 + Tailwind v4 + ECharts 6 + Lucide），在 `frontend/src/components/primitives/` 下自研一组可控、零臃肿的现代组件（合计 < 700 行代码）：

| 组件文件 | 职责 | 核心现代技术 / 约束 |
|---|---|---|
| `Popover.tsx` | 通用锚点浮层容器 | 点击外部关闭 + `Escape` 关闭 + 视口边缘防溢出；进入动画使用 `@starting-style` / CSS transition |
| `Select.tsx` | 自研精密下拉选择器 | **彻底替代样式错乱的原生 `<select>`**（根治双箭头 Bug），支持 `aria-label`、键盘上下/回车导航、`disabled`、紧凑/常规双尺寸，对外暴露类似受控 `value` / `onChange(value)` API |
| `ActionMenu.tsx` | 溢出菜单（`···`） | 基于 `Popover`，支持分组分割线、普通项与危险项（`danger` 红色高亮），用于收纳会话重命名/重置/归档等低频操作 |
| `ResizablePane.tsx` | 可拖拽分栏容器 | 基于 Pointer Events 的 `1px` 隐形拖拽分割条（Hover 呈现 `2px` 钴蓝指示线，双击恢复默认比例），并持久化宽度至 `localStorage` |
| `ProseTable.tsx` | Markdown 精密数据表外壳 | 专用于 `Markdown.tsx` 的 `table` 渲染器：横向滚动容器 + 粘性不折行表头（`white-space: nowrap`）+ 长溯源串（`sim_*/g120_sim_v1/...`）紧凑短签化 |
| `CollapsibleStepGroup.tsx` | 折叠式 Agent 步骤组 | 基于 CSS `grid-template-rows: 0fr -> 1fr` 平滑展开；将同轮次多个工具调用聚合为一行简洁进度胶囊，展开后按人类可读摘要展示，原始 JSON 二级按需展开 |
| `CommandPalette.tsx` | `⌘K` / `Ctrl+K` 快捷命令面板 | 基于原生 `<dialog>` + 轻量模糊过滤：支持快速新建会话、切换导航页面、切换设备数据源（Stage 3 可选增强，不阻塞核心验收） |

> **关键兼容约束（防止破坏现有 Vitest 测试）**：
> - 凡现有单测通过 `getByLabelText` / `getByRole("combobox")` / `getByRole("textbox")` / `getByRole("button", { name })` 查找的控件，必须保留等价的可访问名称与语义角色（例如 `Select` 触发器设 `role="combobox"`、`aria-expanded`、`aria-label`，或保留清晰可测的 `aria-label`）。
> - `AppNavigation` 在 `56px` 图标轨模式下，文案必须使用 `.sr-only` 保留在 DOM 中，同时配 `title` / Tooltip，确保 `screen.getByText("诊断工作台")` 依然通过且满足无障碍规范。

---

## 4. 分页面布局与交互重构蓝图

### 4.1 登录页（`LoginPage.tsx`）
- **布局**：废除 50/50 蓝白双栏，改为全屏浅灰精密工程点阵画布（subtle CSS dot-grid + 底部一条极淡的静态/微动 SVG 工业波形装饰线），居中单卡片（`width: min(380px, calc(100vw - 32px))`）。
- **文案瘦身**（总字数压减 80%）：
  - 顶部：`TuAgent` 图标与字标 + 一行小字 `SINAMICS G120 诊断工作台`
  - 表单：仅保留必要字段与占位符（登录态：`用户名或邮箱`、`密码`（带显隐切换按钮）、主按钮 `登录`；注册态展开 `邮箱`、`显示名称`、`确认密码`）
  - 底部：一行轻量切换 `没有账号？注册` / `已有账号？登录`
- **删除项**：删除左侧大蓝块、双行口号、`DIAGNOSTIC WORKBENCH`、3 个功能徽章、底部版权小字、右侧 `欢迎使用 TUAGENT` 与多余副标题。

### 4.2 全局导航与壳层（`AppLayout.tsx`）
- **左侧全局导航收窄为 `56px` 极简图标轨**（`--bg-subtle` + `1px` 右边框）：
  - 顶部：`34px` 钴蓝圆角品牌图标。
  - 中部：3~4 个核心路由图标（诊断工作台 / PDF 知识库 / 诊断报告库 / 管理员后台），激活态采用圆角浅蓝底 + 钴蓝图标；悬停弹出精致右侧浮标 Tooltip。
  - 底部：用户首字头像按钮，点击弹出 `Popover` 展示用户名、角色、会话/归档统计数与「退出登录」。
- **全面移除常驻 `103px` `.page-header` 大横幅**：
  - `/workspace` 直接由会话顶栏承担头部（高 `48px`），纵向多出 `103px` 阅读区。
  - `/manuals`、`/reports`、`/admin` 改为 `56px` 紧凑单行页头（左：简洁 `18px` 标题；右：唯一主操作按钮如「上传 PDF 手册」），取消英文眉标与长句副标题。

### 4.3 工作台空间重构（`WorkspacePage.tsx` + `SessionContext.tsx`）
```text
┌────┬──────────┬──────────────────────────────────┬────────────────────────┐
│ 56 │ 240px    │ 48px 会话顶栏：标题    [···] [面板] │ 48px 检查器顶栏：[分析|波形|原文] │
│ px │ 会话栏    ├──────────────────────────────────┼────────────────────────┤
│    │ (可折叠)  │                                  │                        │
│ 导 │ + 新会话  │    居中舒适阅读区 (max 780px)      │  • 实时推理进度 & 摘要卡 │
│ 航 │ 🔍 搜索   │    - 用户消息：右对齐轻气泡         │  • 健康占比 / 故障计数   │
│ 轨 │          │    - 工具调用：单行可展开步骤组      │  • 结构化诊断证据(如有)  │
│    │ 会话列表  │    - Agent回复：杂志流 + 滚动表格  │  • 自动推断设备源的波形  │
│    │ (无大表单)│                                  │  • 点击引文直达PDF原文   │
│    │          ├──────────────────────────────────┤                        │
│    │          │ [⚡ sim_normal ▾] [⏱ 1h ▾] [📖 全部▾]│   ← 1px 可拖拽分割条    │
│    │          │ ╭──────────────────────────────╮ │                        │
│    │          │ │ 描述设备现象或故障代码…   [发送] │ │                        │
│    │          │ ╰──────────────────────────────╯ │                        │
└────┴──────────┴──────────────────────────────────┴────────────────────────┘
```
1. **释放会话侧栏**：
   - 删除 `#session-context` Portal 挂载点与 `.session-footer` 文案；侧栏只专注呈现「新建会话 + 搜索 + 会话列表」，并支持一键折叠为完全隐藏，在窄屏或长报告阅读时把最大空间还给正文。
2. **上下文浓缩为输入框上方微胶囊栏（`ContextPillBar`）**：
   - 替换原先占满半屏的 `SessionContext` 常驻表单，在 Composer 正上方一行展示 3 个紧凑胶囊：
     - **设备源胶囊**：显示当前选中源或 `自动识别设备`（若对话中 Agent 已推断出 `sim_normal`，以轻提示展示 `自动: sim_normal`），点击弹出 `Popover` 切换。
     - **时间窗胶囊**：显示 `最近 1 小时` / `固定区间` / `不限时间`，点击弹出小浮层（内置 5m/1h/6h/24h 快捷分段 + 自定义秒数或起止时间）。
     - **手册范围胶囊**：显示 `全部手册` / `全局手册` / `私有手册`，点击直接切换。
3. **对话顶栏按钮 5 合 2**：
   - 左：侧栏显隐图标 + 会话标题（简洁一行）。
   - 右：仅保留 `···` 溢出菜单（`ActionMenu`：重命名、重置对话、归档会话） + 右侧分析面板开关按钮（带状态点提示）。
4. **对话内容去噪**：
   - 删除每条消息重复的 `你 · 工程师` / `TuAgent · 诊断助手` 头；用户消息右对齐浅灰蓝轻气泡，助手消息左对齐简洁排版。
   - 保留必要的运行控制按钮可访问名（`诊断问题` 输入框、`开始诊断`、`停止生成`、`继续生成`、`刷新会话结算状态`）。
   - 去掉输入框底部的免责小字墙，改为极轻量单行提示或收进发送栏内部。

### 4.4 右侧“实时分析与证据检查器”架构设计（核心升级）

#### 4.4.1 Tab 结构整合（4 合 3）
将右侧 Tab 从 `证据 / 波形 / 原文 / 链路` 精简为 **`分析` / `波形` / `原文`** 三个高频工程视图：
- **`分析`（默认）**：按优先级自上而下呈现——① 正式归档证据（若有 `DiagnosisRecord`） → ② 实时推理摘要与工具快照卡（对话中和普通问答立即展示！） → ③ 可展开的「运行链路与耗时瀑布（Trace）」。
- **`波形`**：实时 ECharts 多信号时序曲线。
- **`原文`**：点击手册引用直接跳页预览 PDF 原文。

#### 4.4.2 面板显隐智能联动策略
- **新建空白会话（无消息、无归档、未运行）**：右侧面板**默认收起**，让欢迎页与快捷问题居中呈现。
- **开始发送问题（进入 `running`）或打开包含工具调用/归档的会话**：自动展开（若用户手动折叠则尊重本次会话中的用户折叠偏好，仅在按钮上点亮脉冲/数量徽点）。
- 支持使用 `<ResizablePane>` 自由拖拽调节右侧面板宽度（范围 `340px ~ 640px`，默认 `420px`）。

#### 4.4.3 前端实时工具投影模块（`frontend/src/lib/liveEvidence.ts`）
在不改动任何后端 API 的前提下，前端新增纯函数解析层 `extractLiveEvidence(messages, liveTools)`，统一消费 **历史消息中的 `tool_result`（含 `content` 和 `details_json`）** 以及 **SSE 实时流中的 `tools`（含 `arguments`、`state`、`duration_ms`、`summary`）**：

1. **工具中文映射表（人类可读）**：
   - `load_skill` → `加载诊断技能`
   - `get_signal_metadata` → `读取信号元数据`
   - `summarize_device_health` → `设备运行健康统计`
   - `find_code_events` → `检索故障与告警事件`
   - `summarize_telemetry` → `遥测分段统计`
   - `query_telemetry` → `查询遥测采样点`
   - `lookup_drive_code` → `检索驱动故障码手册`
   - `search_manual` → `检索技术手册片段`
   - `submit_diagnosis_record` → `核验并归档诊断证据`
2. **自动推断遥测上下文（`inferredTelemetry`）**：
   - 按时间倒序扫描本会话所有遥测类工具调用的 `arguments` JSON（`summarize_device_health`、`find_code_events`、`summarize_telemetry`、`query_telemetry`、`get_signal_metadata`），提取最近一次合法的 `table_name` 与时间窗口（`start_ms`/`end_ms` 或 `last_seconds`）。
   - `TelemetryChartPanel` 的优先级升级为：
     1. 选中的 `DiagnosisRecord`（`diagnosis.table_name` + `recordWindow`）
     2. 用户显式配置的 `session.default_source` + `sessionWindow`
     3. **自动推断的 `inferredTelemetry.table_name` + `inferredTelemetry.window`**（并在顶部标注轻徽章 `已从对话自动识别 · sim_normal`）
3. **实时快照卡片提取（零报错防御性解析）**：
   - **设备健康卡**（来自 `summarize_device_health` 的 `details_json` 或解析成功后的 JSON `content`）：渲染 `RUNNING / STOPPED / FAULT` 三态占比条、`新故障 / 新告警` 计数徽章、以及关键信号（如 `dc_voltage`、`current_actual`、`speed_actual`、`motor_temp`）的 `latest / max / min` 紧凑指标网格。
   - **事件检索卡**（来自 `find_code_events`）：展示检索字段（`fault_code` / `alarm_code`）、`new_trigger_count`、`event_count` 及最近触发码/时间。
   - **手册命中卡**（来自 `lookup_drive_code` / `search_manual`）：提取命中的故障码、文档编号、版次、页码与摘录，提供可点击跳转至「原文」Tab 的 `[doc · P页]` 按钮。
   - **实时步骤列表**：当 SSE 正在运行或尚未形成结构化快照时，实时展示当前每个工具的运行状态（加载动画 / 成功绿点 / 失败红点 + 耗时 `ms` + 参数摘要），彻底消除对话过程中的空白等待感。

### 4.5 知识库、报告库与管理后台瘦身
- **`ManualsPage.tsx`**：
  - 去掉 `.info-strip` 宣传横幅、英文眉标与副标题；保留紧凑单行页头 + 「上传 PDF 手册」主按钮。
  - 筛选栏全部切换为自研 `<Select>`，根治双箭头；表格行留白紧凑清晰，构建中进度条使用精细 `4px` 轨道。
- **`ReportsPage.tsx`**：
  - 去掉右上角与分页器重复的 `N 份归档` 徽章与副标题；筛选栏换用自研 `<Select>`。
  - 报告卡片左侧增加 `3px` 语义色条（红/琥珀/绿）突出诊断结论类型，故障码使用等宽胶囊标签。
- **`AdminPage.tsx`**：
  - 同步切换为紧凑 `56px` 页头与自研 `<Select>`，保持现有 RBAC 逻辑与测试兼容。

---

## 5. 质量红线与兼容性约束

1. **严禁破坏既有 23 项前端单测与 44 项后端单测**，并针对新增的自研原语与 `extractLiveEvidence` 补充单元测试。
2. **禁止修改后端 API 契约与 `src/tuagent/` 核心代码**（遵循 `AGENTS.md` 单向边界）。
3. **验证门槛**：每个实施阶段完成后必须全部通过：
   ```powershell
   cd frontend
   npm run typecheck
   npm run lint
   npm test
   npm run build
   ```
4. **实机视觉回归**：Stage 2 与 Stage 3 完成后需在真实浏览器中检查 `1280×800` 桌面端与 `700px` 窄屏响应式效果，确认零双箭头、零表格断字、零水平溢出、对话中右侧面板实时有内容。

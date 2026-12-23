# UI v2 Stage 3 验收记录

[UI v2 前端重构 · 任务进度](../../../progress/2026-12-01-001-frontend-redesign.md) · `a594afd`

日期：2026-12-01。范围：纯前端工作台空间重构、对话降噪、实时分析检查器，以及两项 Stage 2 样式修补。

## 交付与设计

| 文件 | 变更 |
|---|---|
| `frontend/src/pages/WorkspacePage.tsx` | 删除 103px 顶栏、上下文 Portal、消息角色头与底部说明；48px 会话顶栏、就地重命名、ActionMenu、240px 可折叠列表、ResizablePane、检查器自动显隐 |
| `frontend/src/components/SessionContext.tsx` | 输入区上方设备/时间/手册三胶囊，Popover 按需配置；保留北京时间换算、七天范围校验、运行中禁用及原有更新契约 |
| `frontend/src/components/LiveAnalysisPanel.tsx`（新增） | 正式归档置顶、多归档 Select、健康/事件/手册快照、实时步骤与折叠 Trace；缺失数据使用「—」，不伪造零值 |
| `frontend/src/components/ToolCallTimeline.tsx` | 同轮调用压缩为默认收起的步骤组，保留 DOM 与二级参数/摘要，中文名、原工具名、状态、耗时 |
| `frontend/src/components/Markdown.tsx` | 表格接入 ProseTable；仅 AST inlineCode 溯源引用转为可复制短签，代码块不受影响 |
| `frontend/src/components/TelemetryChartPanel.tsx` | 归档 > 显式会话 > 推断上下文；自动识别徽章、1～6 项信号 Popover；窄图时间轴减少刻度并隐藏重叠标签 |
| `frontend/src/components/TraceWaterfallPanel.tsx`、`PdfViewerPanel.tsx` | 历史运行与 PDF 缩放使用自研 Select |
| `frontend/src/styles.css` | 清除旧工作台/Portal/响应式冲突规则，冷白紧凑工作区；dialog margin:auto、报告摘要三行截断 |
| `frontend/src/components/__tests__/live-analysis.test.tsx`（新增） | 10 项：分析快照、归档、截断回执、微胶囊、Markdown、折叠步骤 |
| `frontend/src/components/__tests__/telemetry-inference.test.tsx`（新增） | 4 项：自动加载、来源优先级、显式不限时间、信号选择上限 |
| `frontend/src/components/__tests__/run-controls.test.tsx` | 保留原有 2 项，新增 2 项检查器显隐及切换会话复位 |
| `frontend/e2e/workbench.spec.ts` | 保留原有 8 项覆盖，按新交互调整上下文/Trace 入口；新增 2 项 Stage 3 端到端测试 |
| `docs/plans/2026-12-01-001-frontend-redesign.md`、`docs/plans/2026-11-30-001-web-platform.md`、`docs/progress/README.md` | Stage 3 勾选完成，更新当前状态与维护说明 |

不修改 `backend/`、`src/tuagent/`、API 类型/契约、`frontend/package.json` 或锁文件；零新增依赖。Stage 1 解析内核与原语直接复用。`DiagnosisEvidencePanel` 保持独立无归档空状态、Markdown、导出及引文行为。

## 显隐与空间策略

- 全新空会话右栏默认关闭；历史消息/工具/归档或开始运行时自动展开。手动收起优先于后续工具事件和运行，当前会话收到新归档时展开；切换会话重置手动偏好。
- 检查器默认 420px、范围 340～640px，Pointer Events 拖拽、双击复位与 `tuagent-inspector-width` 持久化沿用原语。
- 1280×800 下已选会话默认收起左侧列表：56px 全局轨 + 803px 对话列 + 1px 分隔条 + 420px 检查器；关闭检查器后对话列 1224px，正文仍居中限制 780px。1440px 及以上默认显示会话列表，用户可自行折叠。
- <=1000px 检查器在对话下方纵向排列；390×844 下工作区减去 52px 导航高度，列表可覆盖展开，表格/PDF 在各自容器内滚动，无页面横向溢出。
- 上下文推断只用于展示与波形，不暗中写回会话配置。显式选源且时间模式为 none 时仍提示配置时间窗；不会借用另一设备的推断窗口。

## 最终验证

在 `frontend/` 按以下顺序执行；全部退出码 0：

| 命令 | 实际结果 |
|---|---|
| `npm run typecheck` | `tsc --noEmit` 通过，严格模式零类型错误 |
| `npm run lint` | `eslint . --max-warnings 0` 通过，零警告 |
| `npm test` | 12 个测试文件、76 项通过（原有 60 + 新增 16），6.91s |
| `npm run build` | Vite 7.3.8 构建成功，2468 模块，5.88s |
| `npm run test:e2e -- --grep-invert 'real FastAPI'` | Chromium 10 项通过（原有 8 + 新增 2），31.6s；排除真实 FastAPI 项 |

构建仍有既有 ECharts 分包 591.04 kB（gzip 200.27 kB）非阻塞提示；Playwright 的 NO_COLOR/FORCE_COLOR 提示来自执行环境。均不属于 ESLint 警告。

补充检查：`git diff --check` 通过；`frontend/src` 无原生 `<select>`、`#session-context`、`.session-footer` 或 `.chat-footnote` 残留；受保护目录及依赖文件无差异。

## 回归覆盖与选择器调整

- 原有 evidence、markdown、permissions-tools、run-controls、window 测试保持通过。保留 `historyTools`、`ToolState`、`toBeijingInput` 导出，以及诊断问题、开始诊断、停止生成、继续生成、刷新会话结算状态的可访问名称。
- 原工作台 E2E 的「6 小时」操作前先点击「时间窗口」胶囊；旧「链路」Tab 改为「分析」Tab 内展开「运行链路与耗时」，旧「证据」Tab 改为「分析」。其他原有鉴权、页面权限、上传轮询、导出、PDF Range、SSE 和管理员覆盖继续保留。
- 新 E2E 验证健康/事件/手册投影、无归档普通问答、手动收起保留、推断波形、信号最大 6 项、PDF 缩放、拖拽持久化/双击复位、240px 侧栏、菜单重命名及 1280×800/390×844 无横向溢出。
- 既有 Stage 2 回归继续检查 1280/700/390px 壳层和二级页；增加原生 select 零残留检查与原生 dialog 水平/垂直居中断言。
- 单测额外验证新归档打破手动折叠、会话切换复位、未完整手册引用不可跳转、截断 SSE 不生成虚假快照，以及显式会话时间优先级。

## 桌面与移动截图

以下均为本轮 Playwright 使用合成契约数据生成并逐张检查的浏览器截图；不代表真实设备诊断或本轮真实模型调用。

1280×800：居中对话、420px 实时分析检查器。

![桌面工作台](frontend-redesign-stage-3-workspace-desktop.png)

1280×800：自动识别设备的波形与紧凑信号入口。

![桌面波形](frontend-redesign-stage-3-waveform-desktop.png)

390×844：移动对话与三枚上下文胶囊。

![移动工作台](frontend-redesign-stage-3-workspace-mobile.png)

390×844：向下滚动后的分析检查器。

![移动分析](frontend-redesign-stage-3-analysis-mobile.png)

## 交接

UI v2 Stage 1～3 完成。本轮未运行真实 FastAPI/模型或生产部署；原 Phase 5 的 Docker 运行态验证限制不变。可选命令面板不在本次范围。提交仅在本地，不执行 git push。

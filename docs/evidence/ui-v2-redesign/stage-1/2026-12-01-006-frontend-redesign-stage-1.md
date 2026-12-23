# UI v2 Stage 1 验证记录

[UI v2 前端重构 · 任务进度](../../../progress/2026-12-01-001-frontend-redesign.md) · `db201ee`

日期：2026-12-01（Asia/Shanghai）。范围仅为前端基础层，Stage 2/3 尚未实施。

## 交付与边界

- `frontend/src/styles.css`：按技术方案定义 OKLCH 语义令牌；旧 `--blue/--line/--muted/--surface` 保留别名；元素重置进入 `@layer base`。显式关闭原生 select 两种 appearance，固定 SVG 箭头 `14px 14px`；补充无障碍、等宽数字与原语专用样式。
- `components/primitives/`：Popover（受控/非受控、Portal、视口定位、外部点击/Escape/焦点离开关闭）、Select（combobox/listbox 键盘导航）、ActionMenu（分割线/危险项/禁用/焦点返回）、ResizablePane（Pointer Capture、宽度限制、键盘操作、双击复位、可选持久化与隐藏折叠）、ProseTable 与 EvidenceReference（表格滚动/粘性表头/短签复制）。统一导出组件和类型。
- `lib/liveEvidence.ts`：纯函数，不访问网络/存储/时钟。历史按 `seq_no` 排序并以 `run_id + tool_call_id` 配对；完整回执优先于 SSE 截断摘要。输出健康、事件、手册快照与步骤；未知工具保留原名；缺失值用 `null`，不伪造零值。
- 设备推断输出为 `inferredTelemetry: { tableName: string; window: TimeWindow } | null`。参数优先固定合法区间，再采用正数 `last_seconds`；缺时间窗时寻找同一运行、同设备（或未指定设备）的相邻遥测调用，最终默认 3600 秒。拒绝跨设备/跨运行借用时间窗。
- 健康数据适配 `source.table_name`、`requested_range.start_beijing/end_beijing`、嵌套信号 `min/max/latest.value`；事件适配 `latest_confirmed_trigger.trigger`；手册支持单条 lookup、版次 candidates、search hits、数组 JSON 和扁平引用，短摘录最多 240 字符并去重。
- 无后端/SDK/API 契约变更，无 package.json/lockfile 变更，无新 npm 依赖，原有业务页面、ToolCallTimeline 和 Markdown 均未修改。未执行 push。

## 最终本地验证

以下四项在 `frontend/` 下依次执行，退出码均为 0：

| 命令 | 实际结果 |
|---|---|
| `npm run typecheck` | `tsc --noEmit`，无类型错误 |
| `npm run lint` | `eslint . --max-warnings 0`，无错误/警告 |
| `npm test` | **10 个文件、56 项测试全部通过**；原有 23 项完整保留，新增解析 20 项、原语 13 项 |
| `npm run build` | Vite 7.3.8，2460 modules transformed，构建成功（6.34s） |

构建保留既有 ECharts 分包体积提示：591.04 kB，gzip 200.27 kB。该非阻塞提示不是本阶段新增的构建错误。

新增测试覆盖：健康指标/零值与缺失值、事件触发、多结构手册命中与去重、历史排序、跨运行配对、源/时间窗推断、截断 summary、畸形 JSON、输入不变性；选择器禁用/上下键/Enter/Escape、菜单回调与焦点、浮层受控及外部关闭/定位、表格/复制成功失败、分栏键盘/Pointer Events/取消/复位/存储异常/窄容器。

过程中测试发现 JSON 数组字符串手册结果漏解析，修复后最终全量通过；浏览器检查发现窄容器右栏挤掉主栏，已放宽不足空间时的右栏最小宽度以保留左侧，并加入回归测试。

## Chromium 回归与视觉检查

执行 `npm run test:e2e -- --grep-invert 'real FastAPI'`：**5 passed (14.3s)**。覆盖注册/登录/退出、工作台上下文/历史/SSE/证据/波形/PDF/Trace/导出、手册、报告、管理员和移动端。采用现有契约 fixture；排除需要实际 FastAPI/业务数据库的健康检查，此次未启动后端或调用真实模型。

另用本地忽略的 `.smoke/` 原语样例和现有 Playwright/构建工具执行独立浏览器检查（未新增依赖）：

- 原生 select 计算值：`appearance: none`、`-webkit-appearance: none`、`background-size: 14px 14px`，只有一张 SVG 箭头背景。
- Select 键盘跳过禁用项并提交；ActionMenu 触发回调后关闭。
- 实际指针拖动右栏从 420px 调整至 510px，双击回到 420px，关闭后折叠为单栏。
- 1280×800 与 390×844 下边缘浮层均保持在视口内；浏览器运行时错误为 0。
- 已查看现有工作台和原语桌面/移动截图，保留原有页面结构；未把原语样例接入产品路由。

截图仅包含构造数据：

![桌面 Select 与原生单箭头](frontend-redesign-stage-1-desktop.png)

![移动端浮层边界与分栏](frontend-redesign-stage-1-mobile.png)

## 后续接入提示

Stage 2/3 使用统一导出。Select 需提供可访问名称；Popover 使用 render-prop trigger（传入 button props/ref）。ResizablePane 的 storageKey 应随挂载实例保持稳定；容器不足时右栏下限让位于主栏可见性。ProseTable 可作为 Markdown table renderer，引用短签通过 EvidenceReference 单独接入；没有在本阶段改写 Markdown。

实时只有截断 summary 时允许无结构化快照，仍保留步骤与参数推断；后续完整消息刷新后再投影快照。历史步骤取最近一次运行（run_id 为空时按用户消息分组），实时步骤存在时优先展示当前工具集合。快照可来自较早成功调用，后续界面应展示其设备与时间范围，避免将历史数据误作当前运行的新结果。

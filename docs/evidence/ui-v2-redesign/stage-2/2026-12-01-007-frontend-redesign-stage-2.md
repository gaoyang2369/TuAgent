# UI v2 Stage 2 验证记录

[UI v2 前端重构 · 任务进度](../../../progress/2026-12-01-001-frontend-redesign.md) · `e49a142`

日期：2026-12-01。范围：前端登录、全局导航、二级页面与指定的三项原语修补。

## 实现与边界

- `styles.css`：根前景/底色正式使用冷白 OKLCH Token；基础控件、表格、卡片与徽章统一发丝边框、克制圆角。删除旧双栏登录、宽侧栏及宣传条样式；`.compact-header` 单独限定二级页为 56px，保留工作台现有顶栏与内部布局。二级页表格在自身容器内滚动，长文件名与数值不挤压断行。
- `LoginPage.tsx`：380px 上限居中卡片、微点阵背景、品牌与一行副标；完整保留登录/注册字段及动作名称，新增密码显隐（注册确认密码同步切换）。
- `AppLayout.tsx`：桌面 56px 图标轨、<=700px 的 52px 顶部单行导航；导航保留 sr-only 名称与 title；账户 Popover 展示身份及会话/归档统计，退出按钮独立保留一步直达。
- `ManualsPage.tsx`、`ReportsPage.tsx`、`AdminPage.tsx`：56px 页头；移除宣传及重复计数；所有本阶段指定选择器接入自研 Select，包括上传作用域与管理员角色。报告左侧 3px 状态色条、等宽故障码胶囊；保留管理员自我操作禁用及既有权限逻辑。
- `Popover.tsx`：portal 使用 `anchor.current?.closest("dialog") ?? document.body`，兼容原生 modal top layer。
- `Select.tsx`：新增 `className`、`name`，隐藏 input 参与 FormData；禁用时不提交该域。
- `ActionMenu.tsx`：首项聚焦移入仅依赖 `open` 的 effect，父组件重渲染不抢焦点。
- 未修改 `WorkspacePage.tsx`、工作台上下文与分析组件、`backend/`、`src/tuagent/`、API 契约、`frontend/package.json` 或锁文件；零新增依赖。

## 最终验证结果

在 `frontend/` 按以下顺序执行，全部退出码为 **0**：

| 命令 | 实际结果 |
|---|---|
| `npm run typecheck` | `tsc --noEmit` 通过 |
| `npm run lint` | `eslint . --max-warnings 0` 通过，零警告 |
| `npm test` | 10 个测试文件通过，**60 项单测通过**，耗时 5.02s |
| `npm run build` | Vite 7.3.8 构建通过，2466 modules，6.28s |
| `npm run test:e2e -- --grep-invert 'real FastAPI'` | **8 项 Chromium E2E 通过**，24.7s |

保留既有 charts 分包体积提示：591.04 kB（gzip 200.27 kB），属于非阻塞构建提示。Playwright 有宿主 NO_COLOR/FORCE_COLOR 环境提示，不是 ESLint 告警。

### 覆盖与兼容性

- 原有 56 项 Vitest 测试未删除或放宽。新增 4 项：dialog 内 Popover 挂载与 Escape、dialog 内 Select 与隐藏域 FormData、disabled 隐藏域不提交、ActionMenu 父级重渲染保持当前焦点且重新打开聚焦首项。
- 原有 5 项模拟契约 E2E 与选择器原样保留。新增 3 项覆盖登录居中/密码显隐、真实 `showModal()` 下 Select 可点击/选中/提交 global scope/Escape 仅收起下拉，以及多视口导航/二级页/筛选/角色切换。
- 1280×800、700×844、390×844 检查通过：桌面导航实测宽 56px、移动导航实测高 52px、二级页顶栏实测高 56px，三类二级页及工作台页面均无横向溢出。
- 浏览器实际完成原有注册登录/退出、工作台 SSE/波形/Trace/PDF Range/导出、手册上传轮询及管理员权限检查；新增筛选和角色修改交互通过。捕获的页面运行时错误为空。
- 截图审查后修正了移动表格挤压断行；最终五项验证在修正后重新完整执行。
- 一次新增账户测试因精确文本匹配包含统计数字而失败，改为检查账户浮层内容与可见性后通过；未修改既有测试选择器。
- 测试使用合成用户、手册及遥测契约数据；按要求排除 real FastAPI，不代表真实后端或现场设备验收，也未启动真实模型诊断。

## 精简截图

截图来自最终构建的 Chromium E2E，已逐张检查；均为合成测试数据。

| 页面 | 桌面 1280×800 | 移动 390×844 |
|---|---|---|
| 登录 | [桌面登录](frontend-redesign-stage-2-login-desktop.png) | [移动登录](frontend-redesign-stage-2-login-mobile.png) |
| 页面壳层/二级页 | [桌面报告库](frontend-redesign-stage-2-reports-desktop.png) | [移动知识库](frontend-redesign-stage-2-manuals-mobile.png) |

## 交接

Stage 2 完成，Stage 3 尚未实施。工作台的内部三栏、上下文胶囊化、工具步骤聚合与实时分析面板仍是后续任务。本阶段只通过全局侧栏宽度释放空间，未提前接入 liveEvidence。按 AGENTS.md 进行原子本地提交，不执行 push。

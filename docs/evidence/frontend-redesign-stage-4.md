# UI v2 Stage 4：细节抛光与快捷命令面板验收

验收日期：2026-12-01。基线：`a594afd`（Stage 3）。本次完成 Stage 4，UI v2 Stage 1～4 全部收官。

## 交付与文件

| 文件（相对仓库根目录） | 改动 |
|---|---|
| `frontend/src/components/LiveAnalysisPanel.tsx` | 仅正数触发数使用红/琥珀徽章，0/null 使用中性灰；区间精简显示，title 保留原始精度 |
| `frontend/src/lib/liveEvidence.ts` | 新增纯显示函数 `formatBeijingRange`：同日合并日期，跨日精简到分钟，跨年保留年份，未知格式原样返回；signals/fields 汉化，数组显示前两项及总数 |
| `frontend/src/components/TelemetryChartPanel.tsx` | 时间窗独立按归档 > sessionWindow > inferred.window > null 回退；显式设备配「不限时间」也可使用推断窗口，设备源优先级保持不变 |
| `frontend/src/components/primitives/CommandPalette.tsx`、`index.ts` | 新增并导出通用原语及类型；原生 dialog、搜索过滤、combobox/listbox 语义、上下键/Enter、Esc/遮罩关闭、焦点恢复与异步错误显示 |
| `frontend/src/components/AppLayout.tsx` | 导航轨搜索入口；Ctrl+K / ⌘K；按角色导航、新建会话、仅打开面板时拉取最近会话第一页 |
| `frontend/src/styles.css` | 命令面板使用冷白 Token、发丝边框与克制阴影；520px 桌面宽度与移动端边距；chart-caption 下边距 18px |
| `frontend/src/components/__tests__/live-analysis.test.tsx` | 零/未知/正数故障告警颜色与区间原值 title |
| `frontend/src/lib/__tests__/liveEvidence.test.ts` | 同日、跨日、跨年、未知区间与数组摘要 |
| `frontend/src/components/__tests__/telemetry-inference.test.tsx` | 显式设备 + none 使用推断窗口、完全无窗口空态、自动设备仍优先使用显式会话窗口 |
| `frontend/src/components/primitives/__tests__/command-palette.test.tsx` | 快捷键、过滤、循环导航、执行、关闭/焦点、其他模态框与 IME 不抢焦点、失败/重复触发、按需请求与 RBAC |
| `frontend/e2e/workbench.spec.ts` | 保留原有 10 项，新增命令面板真实 Chromium 交互与响应式验收 |
| `docs/progress/current-status.md`、`docs/plans/frontend-redesign-plan.md`、`docs/plans/web-platform-plan.md` | 同步四阶段收官状态与验证结果 |

## 验证结果

最终修复后在 `frontend/` 按以下顺序实际执行，全部退出码为 **0**：

| 命令 | 实际结果 |
|---|---|
| `npm run typecheck` | `tsc --noEmit` 通过，严格类型检查无错误 |
| `npm run lint` | `eslint . --max-warnings 0` 通过，零警告 |
| `npm test` | **13 个文件、93 项测试通过**，7.01s |
| `npm run build` | Vite 构建通过，2469 个模块，5.70s |
| `npm run test:e2e -- --grep-invert 'real FastAPI'` | **11 项通过**，31.9s |

- 单测保留原有 76 项并新增 17 项。旧「显式设备配 none 不借用推断窗口」用例按 Stage 4 新要求改为验证使用推断窗口，没有删除该覆盖。
- 原有 10 项 E2E 及其选择器保持不变；新增 1 项覆盖 Ctrl+K / Meta+K、过滤后 Enter 导航、最近会话、新建 POST、原生 Esc/遮罩关闭、返回触发按钮焦点、桌面居中与移动无溢出。
- 首轮浏览器测试发现卸载后未恢复触发按钮焦点；将 dialog 关闭/焦点恢复放入布局 effect 清理（DOM 移除前），补充单测后重新顺序执行五项命令，全部通过。
- 构建保留既有 ECharts 591.04 kB（gzip 200.27 kB）分包大小提示；Playwright 的 NO_COLOR/FORCE_COLOR 环境提示不影响通过。ESLint 零警告。
- `backend/`、`src/tuagent/`、API 契约、`frontend/package.json` 与锁文件均未修改；零新增依赖。未执行 git push。

## 桌面与移动端截图

截图来自 Playwright 合成契约数据，不代表现场设备或真实模型诊断。本轮按要求排除 real FastAPI 项。

桌面 1280×800：居中原生命令面板；导航、管理员入口、新建与最近会话。

![桌面快捷命令面板](frontend-redesign-stage-4-command-desktop.png)

移动 390×844：导航轨转顶部单行，命令面板保留两侧留白，无横向溢出。

![移动快捷命令面板](frontend-redesign-stage-4-command-mobile.png)

## 维护约定

- 快捷命令最近会话只读取第一页，不额外轮询；读取失败不阻断其他命令，新建失败保留面板并显示错误。
- 已打开其他原生 dialog 时不抢占其快捷键焦点；输入法组合输入不执行命令。原语卸载后旧异步回调不关闭后续新面板。
- 时间精简仅影响显示，不修改回执、归档或查询窗口；未知统计仍显示「—」，不伪造零值。
- Docker 运行态等既有部署待验事项不属于 UI v2 验收范围，状态保持不变。

## StrictMode 实机问题修复补记（2026-12-01）

- 组件改动仅限 `CommandPalette.tsx`：`showModal()` / 清理 `close()` 按 `element.open` 幂等执行；`onClose` 仅在 `event.currentTarget.open === false` 时同步外部关闭状态。
- 在 `primitives.test.tsx` 新增一项回归：StrictMode 中通过 Ctrl+K 打开，模拟原生 `close()` 清除 open 后异步派发事件，刷新任务队列后断言弹窗保持打开、输入可用且可过滤；再外部调用 `dialog.close()`，断言仅同步一次 false 并卸载。测试自行恢复 dialog 方法与计时器。
- 先在旧组件上执行该用例，确认因异步事件导致弹窗消失而失败；修复后全量通过。StrictMode 异步事件由单测模拟，现有 Playwright 生产构建回归未增加用例。
- 在 `frontend/` 按顺序执行，全部退出 0：

| 命令 | 结果 |
|---|---|
| `npm run typecheck` | 通过 |
| `npm run lint` | 通过，零警告 |
| `npm test` | 13 个文件、94 项通过，7.67s |
| `npm run build` | 通过，2469 个模块，5.88s；保留既有 charts 分包大小提示 |
| `npm run test:e2e -- --grep-invert 'real FastAPI'` | 11 项通过，31.8s |

未修改后端、SDK、API 契约或 npm 依赖，未执行 git push。

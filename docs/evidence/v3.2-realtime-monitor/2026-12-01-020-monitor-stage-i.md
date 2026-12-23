# v3.2 Stage I 实时监控与工作台联动验收

[v3.2 监控与长窗查询 · 任务进度](../../progress/2026-12-01-004-realtime-monitor.md) · `2a91b5c`

> 截图在后续精修时刷新。另见 [真实库基准](2026-12-01-021-monitor-dcma-benchmark.md) 与 [七天查询回归](2026-12-07-001-seven-day-queries.md)。

日期：2026-12-01（Asia/Shanghai）。基线：Stage H 本地提交 `9a9e5ee`，接口与后端 114 项测试已完成。本阶段仅修改 `frontend/` 与相关 `docs/`，无 npm/Python 依赖变更，无 SDK、后端、数据库结构或环境文件变更。

## 1. 交付内容

- 新增受鉴权壳层保护的 `/monitor` 懒加载路由，四台设备统一显示 `1#～4# 变频电机` / `DEV-01`～`DEV-04`。原始表名仅用于 API 与路由标识；页面不渲染原始 description/profile_version。
- 四层界面包含 56px 桌面顶栏、设备切换卡、五格 KPI、7:3 波形与事件区、默认折叠的 21 项全量参数表。复用 OKLCH 令牌、发丝边框、JetBrains Mono 与 tabular-nums。
- 信号字典提供 4 组场景预设和最多 6 项分组自定义，温度单位归一为 °C，缺测值显示 `—`。控制字 5247/5246、状态字 567/561/616 与 bit7=128 警告位均有中文解码，未知合法字值显示十六进制。
- 短窗 15m / 1h 与下钻使用同步双联子图、10px 连续运行状态色带、联动时间指针和缩放滑块；两图均叠加故障红实线/淡红区域、报警琥珀虚线/淡琥珀区域。窗口前延续只画阴影，跳码标线使用 code_change_at；Tooltip 置顶激活代码，在确认清除或换码时刻不继续显示旧码。无效值与原始采样断档保留空隙，曲线 connectNulls=false。
- 6h / 24h / 7d 使用 `/health` 四核心均值线与 min..max 包络，底部故障/报警频次柱支持真实 ECharts 点击下钻。长窗日期刻度可区分不同天。7d 初载不请求全量 `/events` 或 `/series`，只在用户选桶/事件时读取局部波形。
- 事件列表可按全部/故障/报警筛选；短窗定位聚焦 `[trigger - 120s, end + 120s]` 并裁剪至现有窗口，长窗事件定位打开触发前后共 15 分钟高清窗口，桶下钻使用实际 bucket_seconds。支持面包屑返回总览。
- Chart 只初始化一次，数据更新调用现有 setOption；增加 MarkArea / AxisPointer、缩放与点击回调，外部缩放使用 silent dispatchAction，既有 ReportChart 行为和测试保持兼容。

## 2. 轮询、触发与联动

| 场景 | 实现与验证 |
|---|---|
| 全厂快照与左轨徽点 | 同一个 Provider 在监控页每 5s 请求 overview，其他页每 15s 请求；徽点复用响应，不另开监控页请求；故障红点优先，其次报警琥珀点，失败隐藏徽点 |
| 短窗 Live | 每 6s 使用同一组绝对起止时间请求 health / series / events(all)；请求替换、设备/窗口切换、离页和隐藏时 abort，过期响应不提交 |
| 长窗暂停 | 6h / 24h / 7d 只加载一次；7d 仅 health；下钻保持暂停 |
| 人工缩放/事件聚焦 | 停止短窗定时刷新并保留分析范围；点击「恢复实时」清缩放、返回短窗并立即拉新 |
| visibilitychange | 后台取消在途请求并停止轮询；回前台恢复先前 Live，手动暂停不被覆盖 |
| 连续 3 次失败 | overview 与短窗数据分别计数，监控页退避并显示重连入口；显式重连重置失败数并拉新；其他页轻量检测仍按 15s 尝试恢复 |
| 新事件横幅 | 以设备、字段、代码、触发/换码时间组成指纹；首次读取仅建立基线，Live 后续新增触发才通知；关闭后同一指纹不再弹出 |
| 双向联动 | 左轨第二入口与 Ctrl+K 可进入监控；工作台设备胶囊可返回相应设备；监控 AI 诊断创建一个会话、携带提示词到工作台，预填并聚焦，清空路由 state，不自动发送 |

## 3. 全仓实测结果

以下命令均在本地执行，退出码全部为 **0**。各端按工作目录分别执行，等价于计划中的串联命令。

| 工作目录 | 命令 | 实测结果 | 退出码 |
|---|---|---|---|
| 仓库根目录 | `python -m unittest discover -s tests -v` | 145 tests，OK，20.521s | 0 |
| 仓库根目录 | `ruff check .` | All checks passed! | 0 |
| `backend/` | `.venv\Scripts\pytest -v` | 114 passed，26.22s | 0 |
| `backend/` | `.venv\Scripts\ruff check .` | All checks passed! | 0 |
| `frontend/` | `npm run typecheck` | tsc --noEmit 通过 | 0 |
| `frontend/` | `npm run lint` | ESLint --max-warnings 0 通过 | 0 |
| `frontend/` | `npm test` | 22 test files，187 passed，12.00s | 0 |
| `frontend/` | `npm run build` | 2484 modules，Vite 构建通过，6.80s | 0 |
| `frontend/` | `npm run test:e2e -- --grep-invert "real FastAPI"` | 22 passed，44.0s | 0 |
| `frontend/` | `npm run test:e2e -- monitor.spec.ts` | 截图归位后专项复验，3 passed，8.0s | 0 |

新增 **27 项 Vitest**：信号工具 9、图表选项 4、监控/导航/联动 11、API 客户端 2、Chart 实例与回调 1。原有 160 项保持通过，其中 ReportChart 39 项未修改。新增 **3 项 Playwright**，原有 19 项保持通过。

构建有既有 ECharts 大分包提示（620.15 kB，gzip 210.15 kB），不阻塞构建；监控页懒加载分包 30.28 kB。测试执行中的 NO_COLOR/FORCE_COLOR 提示不影响结果。

## 4. 浏览器交互与截图核验

Playwright 使用本地 Chromium 和模拟 API 响应；波形由实际 ECharts canvas 渲染，未替换图表组件。每个请求校验 JWT Authorization，注入原始设备描述以验证页面不会泄露，收集 pageerror 并断言为空。

- **1280×800 与 390×844**：四设备、活跃徽点、冷白布局与实际 canvas 可见；切热态预设会请求进风等信号，切回综合核心可悬浮显示 F30002；切设备/15m 后请求对应窗口，事件定位暂停 Live。参数表展开为 21 项，警告位 695 显示「运行 · 含警告位」，不显示 -200。
- **诊断闭环**：事件 AI 诊断只创建一个会话；工作台预填设备名、故障码和时间上下文，输入框获焦、history.state.usr 清空，无自动发送；轻外链回到同一设备监控页。
- **7d 与下钻**：首屏无 events/series 请求；点击真正的事件柱成功打开局部双联波形，返回恢复长窗；Ctrl+K 可检索实时监控入口。
- **1280 / 1050 / 700 / 390px**：断言 documentElement.scrollWidth 不超过视口；移动端展开参数表后仍无页面横向溢出，宽表仅在自身容器内滚动。

下列截图已逐张检查：标题、卡片、数据、事件红黄标注、双联曲线与移动端堆叠可读，状态色带连续，7 天刻度显示日期。截图为指定视口下的完整页面，截图前滚回顶部，避免固定/粘性导航出现在长图中段。

| 截图 | 检查重点 |
|---|---|
| [桌面 1280×800](images/realtime-monitor-desktop.png) | 4 卡、5 格 KPI、7:3 主区、事件标线与持续区间、默认折叠明细 |
| [移动 390×844](images/realtime-monitor-mobile.png) | 顶栏换行、单列设备卡、KPI 分列、双联曲线、事件列表与参数入口，无页面横向溢出 |
| [7 天趋势 1280×800](images/realtime-monitor-week.png) | 跨日刻度、均值与峰谷包络、红/琥珀频次柱、最近事件与下钻入口 |

## 5. 范围与后续

Stage H 的只读聚合和事件契约保持原样；本阶段未触碰 `backend/`、`src/tuagent/`、数据库、package.json 或锁文件。浏览器数据与会话创建均被测试路由模拟，后端回归使用已有离线数据和临时业务测试库，没有向 dcma 写入数据。

本次验收证明前端契约、交互、边界处理和既有功能回归通过。真实 dcma `<100ms` 快照性能、持续采集下的轮询延迟及真实模型诊断仍需独立环境复验，未将模拟测试结果当作现场测量结果。按要求只执行本地原子提交，不推送远端。

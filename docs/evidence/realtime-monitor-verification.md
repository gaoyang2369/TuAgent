# v3.2 Stage I 实时监控与工作台联动验收

> 本文第 1～5 节保留 Stage I 原始验收；第 6 节记录后续 P0/P1 精修及真实 dcma 基准，当前结果以第 6 节为准。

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

## 6. P0/P1 精修与真实 dcma 基准（2026-12-01）

基线提交 `2a91b5c`。本轮按后续精修要求修改 SDK 遥测读取、后端服务与前端；不新增依赖、不改表结构/索引、不改环境配置、不向 dcma 写数据。性能测量使用本机现有配置及真实 `MySQLTelemetrySource`，浏览器交互验收仍使用模拟 API，两者分别记录。

### 6.1 修复与边界保证

- `samples()/history_page()` 在起止为同位数正整数时叠加参数化字符串范围，保留 CAST、正则和数值排序。为保持原来 1～15 位数字正则的语义，同时覆盖前导零补齐到 15 位的表示；跨位数、零、负数等继续走原过滤。历史游标和重复时间戳仍按数值时间戳与 id 排序。
- 最新单行查询从末端 60 秒向后搜索，空窗口按 16 倍扩展且互不重叠，首次命中即为全局最新行。仅增加范围条件仍需排序七天数据，实测热 overview 约 2029.94ms，因此补充此等价查找优化；未改用可能破坏前导零语义的字符串排序。
- overview 复用既有 600 秒元数据缓存，冷读在现有快照事务中执行；热轮询不再重复查四次字典。15 秒摘要缓存、鉴权、无效值过滤与故障语义保持。
- overview 5/15 秒与短窗 6 秒均从上次请求结束后计时；20 秒慢响应测试证明在途请求不会被定时器取消。隐藏、切上下文、卸载仍取消请求，连续三次失败仍暂停。切预设只替换 series，复用同一绝对窗口的 health/events，包括未完成请求；旧 series 迟到不会覆盖新选择。
- 自定义 Popover 为横排复选框、两列分组、12px 常规字重，最大高度 min(420px,70vh) 可滚动；支持 1～6 项，单项生成单子图。双/三联图仅最底图显示时间刻度，代码徽章仅首图顶部水平显示，下图仍保留竖线与阴影，窗口前延续不新增触发线。
- 已降采样短窗的事件定位改为前后 120 秒局部下钻，series 请求 max_points=2000，覆盖一小时事件及缓冲区的 3 秒采样；返回后恢复原窗口。运行时长单位为 `—`，原始秒数留在 title；设备编号为单个文本表达式。

### 6.2 真实库只读基准

复现命令（在 `backend/` 执行）：

```powershell
.venv\Scripts\python -m scripts.benchmark_monitor --runs 10
```

脚本输出每次请求耗时、连接/只读事务启动耗时、中位数、最大值及 EXPLAIN；不输出密码或连接串。计时覆盖服务函数及连接/事务启动，不包含 HTTP/JWT/浏览器网络开销。连续请求确保 overview 摘要缓存命中；每台设备的事件查询使用最近一小时窗口。

修改前同机测量：overview 冷读 **4172.49ms**、热读 **2016.59ms**，DEV-03 的 1h all_events **632.12ms**。这些为基线单次样本，不作为分位数。

修改后最终一轮：

| 操作 | 次数 | 中位数 ms | 最大值 ms |
|---|---:|---:|---:|
| overview 冷读 | 1 | 288.12 | 288.12 |
| overview 热读 | 10 | 88.67 | 96.00 |
| DEV-01 1h all_events | 10 | 89.00 | 96.53 |
| DEV-02 1h all_events | 10 | 91.66 | 5368.70 |
| DEV-03 1h all_events | 10 | 89.04 | 100.51 |
| DEV-04 1h all_events | 10 | 83.31 | 300.12 |

完整耗时样本（ms，不剔除异常值）：

```text
overview warm: 84.57, 94.22, 88.08, 85.15, 87.34, 93.82, 89.27, 89.88, 96.00, 87.22
DEV-01: 89.07, 86.36, 82.76, 86.92, 88.92, 93.68, 91.39, 87.27, 96.53, 91.87
DEV-02: 93.47, 89.85, 95.96, 5368.70, 72.13, 77.33, 94.00, 77.04, 100.31, 84.95
DEV-03: 92.62, 73.31, 82.76, 91.37, 78.62, 99.06, 100.51, 94.48, 77.83, 86.71
DEV-04: 88.60, 74.91, 78.14, 78.35, 98.33, 85.12, 115.07, 81.51, 79.93, 300.12
```

EXPLAIN：`type=range; key=uq_sim_timestamp; rows=1201; Extra=Using index condition; Using filesort`。使用既有唯一 B-Tree 索引；filesort 保留数值时间戳/id 的精确顺序。实际列定义为 varchar(50)，当前数据为 13 位毫秒串，未修改列或索引。

**性能结论与未完成目标**：热 overview 的 10 次样本全部满足本轮 <150ms 目标。四台设备 all_events 中位数均 <100ms，但逐次 <100ms 尚未全部满足；40 次中有 5 次超过 100ms。DEV-02 的 5368.70ms 中有 5336.46ms 消耗在连接/事务启动，余下约 32.24ms；DEV-04 的 300.12ms 中连接/事务启动仅 59.82ms，不能将所有长尾都归因于连接。未改连接重试或数据库运行参数，未通过丢弃异常值宣称达标；连接启动抖动、数据库负载及持续采集下的端到端尾延迟需继续复验。

### 6.3 全仓回归

以下均为本轮最终实测，退出码全部 **0**：

| 工作目录 | 命令 | 结果 |
|---|---|---|
| 根目录 | `python -m unittest discover -s tests -v` | 147 passed，23.762s（原 145 + 2） |
| 根目录 | `ruff check .` | All checks passed |
| backend | `.venv\Scripts\pytest -v` | 115 passed，30.90s（原 114 + 1） |
| backend | `.venv\Scripts\ruff check .` | All checks passed |
| frontend | `npm run typecheck` | 通过 |
| frontend | `npm run lint` | 通过，零警告 |
| frontend | `npm test` | 22 files，191 passed，14.67s（原 187 + 4） |
| frontend | `npm run build` | 2484 modules，6.19s |
| frontend | `npm run test:e2e -- --grep-invert "real FastAPI"` | 24 passed，55.1s（原 22 + 2） |

核心新增测试通过 SQLite 内存 SQL 对照检查索引谓词与原语义等价，覆盖前导零、不同位数、无效字符、边界、重复排序及倒序扩窗；没有为测试写入 dcma。后端覆盖同一快照事务内冷读、缓存命中和 TTL 到期重读。前端覆盖慢请求、切预设保持图表与不重查 health/events、迟到响应隔离、高清定位返回、单子图与标注布局；原 ReportChart 测试保持通过。既有 ECharts 大分包提示不阻塞构建（620.15kB，gzip 210.15kB）。

### 6.4 更新截图与浏览器验收

已重新生成并逐张检查以下截图。Playwright 在 1280×800、390×844 下断言复选框横排、组内双列、浮层尺寸、无横向溢出；等待浮层过渡完成后截图。检查运行时长单位/title、预设切换不新增 health/events 请求且 canvas 保持连接、最少一项选择及高清下钻/返回。既有 1050/700px 响应式与工作台联动回归仍通过。

| 截图 | 本轮检查 |
|---|---|
| [桌面监控](images/realtime-monitor-desktop.png) | 仅底图时间刻度、首图水平代码徽章、曲线与事件区清晰 |
| [移动监控](images/realtime-monitor-mobile.png) | 390px 堆叠无页面横向溢出，图表和事件可读 |
| [七天趋势](images/realtime-monitor-week.png) | 三联图仅底部时间刻度，包络与事件频次保留 |
| [桌面自定义信号](images/realtime-monitor-custom-desktop.png) | 横排复选框、双列紧凑分组、底部选项可见 |
| [移动自定义信号](images/realtime-monitor-custom-mobile.png) | 浮层不超视口，组内双列，选项与单位清晰 |

只执行本地原子提交，不推送远端。真实模型诊断与真实 HTTP 浏览器联调不属于本轮模拟 E2E 的结论。

## 七天查询与工作台回归

2026-12-07 在真实 dcma 上使用 SDK 的只读事务，固定同一结束时间，对 3# 变频电机并发执行默认信号的七天健康统计与故障事件查询。ToolExecutor 时限为 30 秒。下表为最终版本的一次并发抽测，持续负载下的延迟分布仍待采样。

| 工具 | 窗口采样点 | 回执状态 | 端到端耗时 |
|---|---:|---|---:|
| `summarize_device_health` | 201,599 | `ok` | 12.26 秒 |
| `find_code_events` | 201,599 | `ok` | 5.52 秒 |

MySQL 5.7.44 对同宽长窗按原始时间戳、行 ID 排序时，自选计划仍显示 `ALL / Using filesort`。使用已存在的 `uq_sim_timestamp` 后，采样 SQL 的 `EXPLAIN` 返回 `range / uq_sim_timestamp / Using index condition`。SDK 回归另行覆盖混合前导零、同一时间戳的多行、逆序、游标边界与缺少索引时的回退。

| 验证范围 | 命令 | 结果 |
|---|---|---|
| 核心 SDK | `python -m unittest discover -s tests -v`、`ruff check .` | 149 项通过，Ruff 通过 |
| 后端兼容回归 | 在 backend 中运行 `.venv\Scripts\pytest -v`、`.venv\Scripts\ruff check .` | 115 项通过，Ruff 通过 |
| 前端 | `npm run typecheck`、`npm run lint`、`npm test`、`npm run build` | 204 项通过，类型、静态检查与构建通过 |
| Chromium 模拟 API | `npm exec -- playwright test --grep-invert "real FastAPI"` | 25 项通过 |

浏览器断言覆盖草稿入口聚焦、推荐卡垂直居中、输入框增高到 160px 后回缩、窄屏展开规划时收起侧栏，以及 1280px 下四张监控卡标题与徽标的对齐。工具回执与会话操作的 Vitest 回归覆盖历史 3024 超时文案、首发创建失败后重试、重复提交、活跃故障与报警推荐、非当前会话管理和当前会话归档。Vite 仍提示现有图表分包超过 500 kB。

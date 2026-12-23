# v3 升级完整回归验收记录（Stage E）

[v3 规划与图表 · 任务进度](../../progress/2026-12-01-002-product-v3-upgrade.md) · `fb2ae0e`

日期：2026-12-01。基线提交：`09c1293`（Stage D）。本次完成 Stage E 交互收口，并执行核心 SDK、后端和前端全部要求的回归命令。

## 验收范围与结论

Stage A～E 的本轮授权范围完成。按用户明确允许的“排除 real spec 或按项目既有 E2E 方式执行”，浏览器采用生产构建 + Chromium + 离线 API/SSE 契约数据，排除 `real FastAPI`。本轮没有调用真实模型、业务 MySQL 或工业遥测库，不把模拟 E2E 结果表述为真实模型三场景通过。

本次源码变更仅涉及 `frontend/`，其余变更为计划、进度与本验收记录。未新增 npm 依赖，未修改核心 SDK、后端、数据库模型/迁移、根依赖、环境文件或任何密钥配置。

## Stage E 交付核对

| 项目 | 实现与验证 |
|---|---|
| 停止生成 | `createRunControl` 管理单次运行；立即 abort 本地控制器并按已知 run_id 通知后端，重复停止合并，通知失败允许重试。run_start 迟到时仍可取消；已结束运行不重复通知。停止按钮不受 activeRun/action.busy 限制。 |
| 路由/会话卸载 | ActiveConversation 的清理函数复用取消控制；AppLayout 导航及按 session key 替换会话均经过该清理路径。已卸载/旧运行不再更新当前 UI；结算历史读取也使用相同 AbortSignal。 |
| 停止后恢复 | 本地流中断后解锁输入，显示停止提示与现有“刷新会话结算状态”入口，继续能力由回读历史/服务端回执恢复；意外 EOF 同时尝试取消后端。 |
| 智能吸底 | 记录用户滚动位置，只在距底部严格小于 80px 时跟随；LayoutEffect 与 ResizeObserver 覆盖文字及图表高度变化。取消旧 smooth 样式，避免异步滚动与距离判定冲突。 |
| 重命名/重置 | 编辑时从最新 session.title 初始化，支持 Esc 与取消，不提交未保存草稿。重置确认后清理消息、规划、工具、引用、错误、输入与手动展开状态。 |
| 搜索防抖 | 会话、手册、报告、用户主搜索复用 `useSearch`，输入即时显示、250ms 后提交查询；查询与页码归一同时更新，卸载清除定时器。 |
| 确认弹窗 | 会话重置/归档、手册删除、报告删除全部替换原生 confirm，复用原生 dialog 包装的自研 ConfirmModal；默认聚焦取消，支持 Esc、异步防重复、失败留在弹窗中重试。 |
| 快捷新建 | Ctrl+K 新建导航附带刷新标记，已有 Workspace 订阅标记重新读取侧栏列表。 |
| 引用复制/异常边界 | EvidenceReference 显示 1.5 秒可见“已复制”，复制内容保持原始引用；失败文案可见。main.tsx 路由外加入 ErrorBoundary，提供重新加载与返回工作台，不向页面回显内部异常。 |
| Trace 查询 | API 发送 session_id 与页码，移除全量分页扫描和前端会话过滤。保留显式未过滤 list 调用兼容性；TraceWaterfallPanel 按需分页，切会话重置选择与页码，旧记录仍可翻页访问。 |

## 三端完整验证

所有命令最终均退出 0：

| 工作目录 | 命令 | 结果 |
|---|---|---|
| 根目录 | `python -m unittest discover -s tests -v` | 139 项通过，12.152 秒 |
| 根目录 | `ruff check .` | All checks passed |
| `backend/` | `.venv\Scripts\pytest -v` | 73 项通过，24.04 秒 |
| `backend/` | `.venv\Scripts\ruff check .` | All checks passed |
| `frontend/` | `npm run typecheck` | TypeScript 无错误 |
| `frontend/` | `npm run lint` | ESLint 零错误、零警告 |
| `frontend/` | `npm test` | 21 个文件、177 项通过，11.08 秒（原 154 + 新增 23） |
| `frontend/` | `npm run build` | 2474 个模块；构建通过 |
| `frontend/` | `npm run test:e2e -- --grep-invert 'real FastAPI'` | 14 项通过，33.6 秒（原 12 + 新增 2） |
| 根目录 | `git diff --check` | 通过 |

核心测试保留诊断记录负面校验、原始统计与规划/报告规程覆盖；后端测试保留鉴权、多用户 IDOR、双数据源隔离、SSE/中断结算、手册权限、Trace 过滤及汇总口径覆盖。测试使用临时数据和离线模型/遥测替身。

新增前端用例覆盖：无 run_id 停止、迟到 run_id、卸载取消、结算读取取消、取消通知失败重试、已结束运行清理、0/79/80/400px 距离、自动标题与取消重命名、确认重置、四页防抖、页码原子复位、确认失败/重复/Esc、引用反馈、全局异常兜底，以及 Trace 参数编码/指定页单请求。

新增 E2E 使用真实浏览器事件验证：无 run_id 停止后不自动重新提交；真实 ReadableStream 取消；用户上翻保持位置/回到底部 79px 后恢复跟随；切页通知后端；快捷新建刷新侧栏；重命名 Esc；确认弹窗焦点与取消不发写请求。原有登录、权限、手册上传/PDF Range、规划自动显隐、图表悬停/图例/复制/导出与多尺寸回归全部保留。

已检查 `.smoke/stage-e-confirm.png` 及回归生成的桌面/移动截图（位于 frontend 的忽略目录，不提交截图与临时测试产物）。

## 验证中发现并修复的问题

1. 实际 Chromium 中，停止成功后 React 复用原按钮为默认提交按钮，原点击触发新的 run。对停止/提交按钮使用不同 key、明确类型并阻止停止点击默认行为；E2E 断言首次停止后总启动次数仍为 1。
2. 原 `scroll-behavior: smooth` 使程序滚动位置异步变化，与 <80px 判定和 ResizeObserver 竞争。改为即时定位，真实浏览器的“上翻保持/接近底部继续跟随”用例通过。
3. React autoFocus 早于 dialog.showModal，取消按钮未获得焦点。改为弹窗挂载后显式聚焦取消，验证焦点及 Esc 恢复。
4. 更新原“遍历全量 Trace”的断言为服务端会话分页契约；补充取消 API mock，修正新增测试的 Overview 字段与 PDF.js 测试替身。最终没有失败、跳过的前端单测或未处理的测试异常。

## 后续真实环境复验与既有限制

- 本轮未执行的真实模型三场景：未选设备时生成报告应主动澄清；3# 变频电机近一周报告应呈现六章节及 2～3 张有工具数据依据的图表；日常异常查询应默认最近一小时。这些规则分别有核心规程/Prompt、后端注入与前端契约回归支持，但不等于真实模型行为已实证。
- 双数据源隔离与用户授权校验仍由既有后端 Service 强制执行；前端 session_id 查询不替代权限校验。图表结构合法不证明数据真实性或设备因果关系。
- ECharts 分包 615.18 kB（gzip 208.85 kB）仍有超过 500 kB 的非阻塞构建提示；未掩盖该提示或新增依赖。
- Docker 主机验证、TLS/备份、真实厂家大 PDF、在线向量和多用户容量/长期稳定性仍为既有生产化跟进事项，本轮不宣称生产部署完成。

阶段证据索引：[Stage A](2026-12-01-011-product-v3-stage-a.md)、[Stage B](2026-12-01-012-product-v3-stage-b.md)、[Stage C](2026-12-01-013-product-v3-stage-c.md)、[Stage D](2026-12-01-014-product-v3-stage-d.md)。

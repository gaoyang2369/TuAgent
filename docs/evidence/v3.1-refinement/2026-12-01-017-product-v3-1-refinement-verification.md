# v3.1 完整回归验证记录（Stage G）

[v3.1 实机精修 · 任务进度](../../progress/2026-12-01-003-product-v3-1-refinement.md) · `b0e716b`

日期：2026-12-01。基线提交：`187d7db`（Stage F）。本次完成 Stage G 前端体验与交互收口，并按根目录 → 后端 → 前端顺序执行完整回归。

## 范围与结论

Stage F～G 计划中的授权任务全部完成。Stage F 的交付及证据见 [Stage F 验收](2026-12-01-016-product-v3-1-stage-f-verification.md)；本次只修改 `frontend/`、计划、进度和本记录。未新增 npm 依赖，未修改核心 SDK、后端、数据库模型/迁移、环境文件或密钥配置。

浏览器验收使用生产构建、Chromium 和模拟 API/SSE 契约数据，按用户指令排除 `real FastAPI`。没有运行真实模型、业务 MySQL 或工业遥测库联调；真实模型的报告质量复验仍是后续工作。

## 三端完整验证

以下命令最终均退出 **0**：

| 顺序 | 工作目录 | 命令 | 最终结果 |
|---|---|---|---|
| 1 | 根目录 | `python -m unittest discover -s tests -v` | **145 passed / OK**，13.995 s |
| 2 | 根目录 | `ruff check .` | All checks passed |
| 3 | `backend/` | `.venv\Scripts\pytest -v` | **78 passed**，22.18 s |
| 4 | `backend/` | `.venv\Scripts\ruff check .` | All checks passed |
| 5 | `frontend/` | `npm run typecheck` | TypeScript 无错误 |
| 6 | `frontend/` | `npm run lint` | ESLint 零错误、零警告 |
| 7 | `frontend/` | `npm test` | **22 files / 199 tests passed**，13.76 s |
| 8 | `frontend/` | `npm run build` | 2475 modules transformed，7.09 s |
| 9 | `frontend/` | `npm run test:e2e -- --grep-invert "real FastAPI"` | **19 passed**，43.3 s |

前端单测由 177 增至 199（新增 22 项），模拟 E2E 由 14 增至 19（新增 5 项，并扩充既有交互场景）。既有断言仅随本次明确改变的交互规则调整，例如零工具不提供过程入口、短旁白不立即显示、工具次数排除 `update_plan`、导出文件名增加日期。

非阻塞输出：ECharts 分包约 615.18 kB（gzip 208.85 kB），Vite 保留既有大于 500 kB 提示；Playwright 子进程提示 FORCE_COLOR 优先于 NO_COLOR。核心测试中的预期断流/工具异常日志属于失败恢复用例，最终全部通过。

## 修复与覆盖矩阵

| 验收点 | 实现与验证 |
|---|---|
| 乱序回执与中断历史 | `conversationView` 复制输入后按 seq_no/id 排序，再按运行和工具 ID 配对；时间线以原消息位置插入中断标记。单测覆盖倒序输入、同 seq_no 的 ID 次序、重复调用 ID、输入不被修改。E2E 验证旧中断出现在新提问前。继续能力同样取排序后的时间线。 |
| 按需规划与完成态 | run/turn_start 不自动展开，仅有效 plan_update、assistant_tool_calls、tool_start 展开；保留手动折叠优先。零工具无过程胶囊，有步骤显示完成步数；completed 将遗留 in_progress 显示为 done，保留原始回执。单测与流式/历史 E2E 覆盖。 |
| 重试与错误 | 排除 update_plan 的工具次数及降级步骤，同名失败后成功合并为成功步骤；所有原工具执行仍保留在折叠记录中。invalid_arguments、tool_reported_error、timeout 等映射为中文，记录和过程备注使用相同中文呈现。E2E 验证 1 条成功步骤、2 次工具调用和中文失败原因。 |
| 停止、EOF 与滚动 | 主动停止保留已输出正文及复制/导出；意外 EOF 解锁输入并提供结算刷新，不调用服务端 abort。新问题强制吸底，滚动浏览时不抢位置。短工具旁白暂缓展示；确认工具轮次后移入过程。用例覆盖迟到 run_start、路由卸载取消、停止正文保留、EOF 后零 abort、结算刷新清除临时状态。 |
| 图表解析安全与容错 | 标签允许尖括号，仍拒绝花括号、控制字符和未知配置；可选 null 归一为省略，空 yAxes 同省略。3/4/6/8 位合法 hex 非预设色回退调色板，危险颜色仍拒绝。同轴补齐缺失 unit，degC/℃/°C 统一为 °C；冲突单位仍拒绝。原始数值、null 数据点及引用不被改写。 |
| 图表可读性 | 未指定 min 的折线启用 scale；双轴右边距 64px；无显式轴上限时纳入参考线并留余量，下方参考线纳入自动下界。全零环图显示空态。单测验证选项及参考线范围；E2E 真实 canvas 验证合法宽松声明、参考线与零值空态。 |
| Markdown 与引用 | 支持带 info string 的引用/缩进/波浪线图表围栏；流式闭合后可绘图且后续 token 不重建图表实例。页码支持 p/P/p./P. 及多种分隔符。保留 raw HTML 不执行与 richText 安全校验。 |
| 多版手册 | 精确文档号/指定版次匹配，跨页汇集；优先 ready，唯一 ready 直接预览，多份 ready 用已有 Select 切换。PDF 保留目标页、仍走鉴权读取。单测覆盖跨页及优先级；E2E 验证切换产生正确 manual_id 的文件请求，失败版次不列入候选。 |
| 设备与界面 | 设备 Popover 在 disabled 时清 open，结束不重弹；显示链路补 sources，证据面板移除内部 profile 字段。规划面板统一 1000px 断点，body 使用 flex/min-height/overflow 约束；收起保留内容完成过渡，隐藏时 inert，尊重 reduced-motion。输入区最大宽度 860px；过程胶囊/关闭按钮 hover 明确。 |
| 防抖与上传 | 主故障码和设备系列输入采用 250ms 防抖，查询与页码同步提交；上传成功同步清输入、已提交查询及待执行计时器。单测验证 249/250ms 边界；E2E 验证上传后只有一次刷新，推进 1000ms 无重复请求。 |
| 重命名与快捷入口 | 重命名自动聚焦，纯空格不可提交；Ctrl+K 新建后重置侧栏搜索；结算刷新清规划、工具、正文、错误、引用、选中过程及自动收起计时器。组件和 E2E 同时覆盖。 |
| 复制与导出 | AnswerActions 通过 displayDeviceText 和设备 registry 输出显示名；文件名包含北京时间日期和安全标题。Clipboard API 不可用或被拒绝时尝试 textarea 选区复制，恢复焦点并清理临时节点；均失败才提示错误。单测与 E2E 核验复制内容、下载内容、日期文件名及原图表数值/页码保留。 |
| 未挂载组件隔离 | `ToolState` 抽到 `lib/toolState.ts`，工作台、对话纯函数及证据提取不再依赖未挂载的工具 UI 文件；旧组件及其回归测试保留，未重新挂载旧实时面板。 |

## 浏览器与视觉证据

19 项 E2E 包含既有登录/权限、PDF 上传与 Range、流式规划、图表 hover/legend、重命名/确认、桌面/移动布局等 14 项回归，以及以下 5 项 Stage G 场景：

1. 乱序中断归位、重试合并、遗留规划末步收敛，1050px/1000px 断点与 hover。
2. 宽松图表声明、参考线、全零环图、p. 页码及 ready 手册版次切换。
3. 零工具 EOF 不取消后端，保留正文、设备菜单不重弹、刷新清除临时态。
4. 两类次级筛选防抖，以及上传复位后无重复查询。
5. 无 Clipboard API 时的选区复制、设备自定义显示名及日期 Markdown 下载。

已查看 E2E 生成的 `frontend/.smoke/stage-g-planning.png` 与 `frontend/.smoke/stage-g-charts.png`：中断位置、完成步骤、折叠失败记录、参考线、空态、冷白配色与布局正常。既有 1280/390px 图表和规划、二级页多尺寸回归通过；截图为本地可重生成的忽略产物，不包含用户真实数据。

## 边界与交接

`git diff --name-only -- src backend tests pyproject.toml frontend/package.json frontend/package-lock.json` 无输出，确认 SDK、后端及依赖未变更。未增加遥测写入或跨用户查询路径；后端既有鉴权/IDOR/只读库隔离与 Stage F 净化后证据核验测试全部通过。

已同步 [v3.1 实施计划](../../plans/2026-12-01-003-product-v3-1-refinement.md)、[总计划](../../plans/2026-11-30-001-web-platform.md) 与 [进度看板](../../progress/README.md)。本次为一个 Stage G 原子本地提交，不推送远端。后续真实模型与 Docker 运行态验收不在本轮模拟回归结果中。

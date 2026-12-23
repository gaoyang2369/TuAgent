# v3 Stage D 验收记录

[v3 规划与图表 · 任务进度](../../progress/2026-12-01-002-product-v3-upgrade.md) · `09c1293`

日期：2026-12-01。范围仅为前端报告图表、回答操作及对应测试/工程文档；Stage E 未实施。

## 交付内容

- `Chart.tsx` 注册 Pie / MarkPoint / Title；挂载时初始化，选项变化调用 `setOption(option, true)`，保留 ResizeObserver，卸载时释放实例。Markdown 的围栏渲染器具有稳定组件身份，追加正文与结束流式均不会重挂已完成图表。
- `lib/reportChart.ts` 与 `ReportChart.tsx` 仅解析严格 JSON 白名单，并构造固定 ECharts 模板。拒绝额外键（含 formatter、原型键）、非有限数值、非法颜色、HTML/富文本标记、长度不匹配、越界轴索引及同轴混用不同单位；不把输入对象直接展开到 ECharts option。
- 资源上限：输入 128000 字符、标签 200 字符、24 个环图分项、512 个横轴点、8 条序列、2 个 Y 轴、16 条参考线。颜色限规范中的五色；数值绝对值不超过 1e15。非法声明只显示紧凑提示，不回显原始 JSON。
- 环图 Tooltip 显示原始精确时长/单位与占比（百分比显示两位小数）；柱图保留确认触发次数，趋势图保留原始数据与 null、不平滑或连接缺口。支持双轴、参考线、十字准星与交互图例。Tooltip 使用 Canvas richText，不使用 HTML DOM 或输入提供的函数；格式化逻辑由前端固定实现。
- 未闭合 `chart` 围栏或流式中的不完整 JSON 显示“正在生成交互图表…”。支持反引号/波浪线围栏，普通代码块行为不变；流结束后的非法数据安全降级。
- 工作台最终回答与报告库详情的 Markdown 入口共用图表和引用徽章；Stage C 的带权限 PDF 预览链路保持复用。报告库 Markdown 入口由原始文本改为正文渲染，结构化证据入口保留。
- 最终助手回答提供复制与 Markdown 下载；复制成功反馈可见 1.5 秒，失败可见；导出 UTF-8 `.md` 保留原始声明和引用并释放 Object URL。用户消息、工具旁白及尚在生成的回答不显示操作条。

## 验证结果

在 `frontend/` 执行：

| 命令 | 结果 |
|---|---|
| `npm run typecheck` | 通过，退出 0 |
| `npm run lint` | 通过，零错误/警告，退出 0 |
| `npm test` | 18 个测试文件、154 项通过（原 118 + 新增 36） |
| `npm run build` | 通过，2470 个模块；ECharts 分包 615.18 kB / gzip 208.85 kB |
| `npm run test:e2e -- --grep-invert 'real FastAPI'` | 12 项通过，31.6 秒 |
| `git diff --check` | 通过 |

新增单测覆盖三种解析/模板、20 组非法输入、精确 Tooltip、空值、双轴参考线、未闭合骨架、Markdown 实例保留、Chart 更新/释放、复制反馈/权限失败、下载内容/URL 清理及工作台操作条范围。既有引用徽章、报告证据、过程分流和权限交互测试继续通过。

新增 Chromium 场景使用真实 ECharts Canvas 验证三图渲染、悬停变化、图例关闭/恢复、浏览器剪贴板与下载、按需 PDF 页码预览、报告库共用渲染器及 390px 无横向溢出。已检查本地截图 `.smoke/stage-d-charts-mobile.png` 与 `.smoke/stage-d-report-desktop.png`（位于 frontend 的忽略目录，不提交二进制产物）。

开发阶段修正了模拟计时器阻塞 FileReader、Windows 剪贴板换行归一化断言，以及全图截图受 Tooltip 延迟消失影响的问题（图例检查改为比较图例局部）。一次并行 Lint 与 Playwright 清理临时目录产生 ENOENT，分开执行后通过。复核发现并修复 Markdown 内联渲染器导致的图表重挂问题，新增生命周期回归覆盖。

## 边界与留待后续

- 未修改 SDK、后端、根依赖、npm 依赖/锁文件或环境文件；未访问真实模型、业务库或遥测库。
- 白名单校验只保证声明可安全展示，不证明模型给出的数据点来自工具回执；数据证据纪律仍由 Stage A 的报告规程与工具保障。此次 E2E 使用离线契约数据，不宣称完成 Stage E 真实全栈验收。
- 构建保留 ECharts 超过 500 kB 的非阻塞分包提示。Stage E 的交互修复与 Trace 服务端过滤仍未勾选。

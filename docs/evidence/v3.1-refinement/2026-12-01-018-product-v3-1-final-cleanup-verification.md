# v3.1 终期收尾修复与仓库整理验收

[v3.1 实机精修 · 任务进度](../../progress/2026-12-01-003-product-v3-1-refinement.md) · `869de1f`、`532d601`

日期：2026-12-01。基线：`b0e716b`，接手时工作区干净。

## 修复与整理范围

- Web 回执净化补齐 `value_conventions` 内部标记、`G120_SIM` 常量、状态字/实际功率/报警码等开发描述，以及遥测行中的设备名称。覆盖两台设备和未知来源回退；原始 `ToolOutput.details`、`ref`、表名、版本、数值与非模拟名称保持不变。单/多索引归档与错源、数值、引文篡改拒绝测试继续通过。
- SDK 规划步骤 ID 去空白并拒绝空值，去空白后仍校验唯一性；报告使用事件桶 `label`，未映射设备标识使用 ASCII 边界替换，覆盖中文紧邻场景。
- 前端输入区外宽 908px（左右各 24px padding，正文宽 860px）；全失败过程显示总步骤数。柱图参考线保留自动零基线，全 `null` 序列不产生无穷边界；环图补齐同组单位，零值空态保留副标题。引用复用 HTTP 剪贴板降级，设备名匹配忽略大小写，图表围栏允许语言标记前空白。
- 删除 v2 的 LiveAnalysisPanel、TelemetryChartPanel、ToolCallTimeline、TraceWaterfallPanel、旧 Trace API 及专属测试；保留权限测试，清理失效 mock；`liveEvidence.ts` 只保留生产使用的工具名称映射。删除单数手册解析函数，跨页、精确版次和多版次测试迁至 `resolveManuals`。按生产引用核对后删除 89 条旧 CSS 规则及专属动画，共享图表、PDF、归档和规划样式保留。
- 真实验收脚本改验规划、正文图表及归档，手册系列传 `SINAMICS G120`，Trace 查询使用服务端会话过滤。本轮只做脚本语法检查，未运行真实模型验收脚本。
- 补齐忽略规则及 Compose/模板的 `AGENT_MAX_RUN_SECONDS=180`；同步 README、前端 README、架构总览、任务计划和交接看板。

## 按序执行的验证

以下命令均退出 0，未安装或新增依赖。

| 目录 | 命令 | 结果 |
|---|---|---|
| 根目录 | `python -m unittest discover -s tests -v` | 145 项通过 |
| 根目录 | `ruff check .` | All checks passed |
| 根目录 | `backend/.venv/Scripts/python.exe deploy/validate_config.py` | YAML、21 个后端配置字段、构建上下文、Nginx 指令通过；敏感受跟踪路径 0 |
| backend | `.venv\Scripts\pytest -v` | 81 项通过（新增 3 项参数化净化回归） |
| backend | `.venv\Scripts\ruff check .` | All checks passed |
| frontend | `npm run typecheck` | TypeScript 通过 |
| frontend | `npm run lint` | ESLint 零警告 |
| frontend | `npm test` | 18 文件、160 项通过 |
| frontend | `npm run build` | Vite 构建通过 |
| frontend | `npm run test:e2e -- --grep-invert "real FastAPI"` | 19 项 Chromium 模拟 E2E 通过 |

补充检查：`node --check frontend/e2e/live-acceptance.mjs`、`git diff --check`、文档相对链接及生产旧符号引用检查通过。前端测试数量变化来自移除旧组件专属用例并增加有效回归，不代表跳过仍在生产使用的功能。

## 目录与边界核对

- 指定的 `frontend/.smoke/`、`frontend/test-results/`、根 `build/`、根 `dist/` 已清出仓库；E2E 再生成的截图与结果也已清出。递归删除被执行环境自动审批以 `blocked by policy` 拒绝，故采用可恢复移出：产物保存在系统临时目录 `tuagent-cleanup-d6e0a8e8c3ac4d7495e41b882f7c9e47`。清理前核对绝对路径、Git 忽略状态与无受跟踪文件。
- 未触碰私有 `.env` / `.env.local`、`.manual/index/`、`docs/diagnosis/F30002.*`、`tests/manual_eval/*`；只更新明确要求的 `.env.docker.example` 模板。
- 根/后端依赖声明、npm 清单与锁文件、数据库模型与迁移、遥测数据层均未改动；SDK 未反向依赖 Web。无 `dcma` 写入，无 Service 权限放宽。
- 后端测试使用隔离测试业务库与离线替身；本轮未调用真实模型或生产数据库。Docker 运行态仍未验证，静态校验返回 `runtime_verified: false`。
- 构建保留既有 ECharts 615.18 kB（gzip 208.85 kB）大分包提示；不阻塞构建。真实模型输出纪律与容器运行态复验仍属后续工作。

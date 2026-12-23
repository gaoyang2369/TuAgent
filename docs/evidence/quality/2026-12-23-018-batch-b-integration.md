# 批次 B 联合回归与归档 · 2026-12-23

[005 Web 多轮评测](../../progress/2026-12-23-005-web-evaluation.md) · [006 Embedding 接入](../../progress/2026-12-23-006-embedding-runtime.md) · [007 检索证据实验](../../progress/2026-12-23-007-evidence-selection.md)

## 集成范围

公共基线为 `78e6b3a`，按下表顺序使用合并提交，保留 16 个原始提交。006 在 `4834cee` 同步主线，人工处理的冲突仅涉及进度和验收索引。三个开发分支的提交均可从 `9c99a22` 追溯。

| 专项 | 开发末次提交 | PR | 合入 main | 结论 |
|---|---|---|---|---|
| 005 | `0bb2003` | [#5](https://github.com/gaoyang2369/TuAgent/pull/5) | `23bcd04` | [多轮纠正、权限隔离、归档和断流重放](2026-12-23-012-web-evaluation.md)纳入后端回归 |
| 007 | `633bb71` | [#6](https://github.com/gaoyang2369/TuAgent/pull/6) | `35a7989` | [四种规则对照](2026-12-23-011-evidence-selection.md)有退步，保留 SDK 行为 |
| 006 | `d14c6f2` | [#7](https://github.com/gaoyang2369/TuAgent/pull/7) | `9c99a22` | [可选向量检索](2026-12-23-014-embedding-runtime.md)和[查询完成后的权限复核](2026-12-23-017-embedding-review.md)通过 |

## 合入后复跑

从同步后的 main 导出 `9c99a22`，核对合入前后 Git 树一致。Linux、Python 3.12.9、Ruff 0.15.21、Node.js 22.23.2。Python 从导出目录的 src、tests、backend 加载。使用临时 SQLite、独立存储、模拟上游，清除向量服务变量。浏览器经本机预览代理访问单独启动的 FastAPI 健康端点，其余交互主要使用模拟接口。

| 检查 | 结果 |
|---|---|
| `python -m unittest discover -s tests -v` | 248 项通过 |
| `python -m pytest backend/tests -q` | 197 项通过，114 条 Alembic 和 Starlette 警告 |
| `ruff check --no-cache .`、`ruff check --no-cache backend` | 均通过 |
| 前端 `npm run typecheck`、`npm run lint`、`npm run build` | 均通过，Vite 提示图表分块超过 500 kB |
| `npm run test`、`npm run test:e2e` | 269 项单测、44 项浏览器用例通过 |
| [诊断脚本回放](../../../tests/diagnosis_eval/README.md) | 以 offline-smoke 运行两次全量，各 20/20，同版逐题比较为 `gate_passed` |
| public-v2 规则复跑 | 按 [004 命令](2026-12-23-008-retrieval-assets.md)在索引副本运行 default 和 rules_items，各完成 38 题，质量通过 11 和 17 题。与 007 归档逐题比对，除 ms 外 76 条全部一致 |
| 仓库外独立权限用例 | 4/4 通过。覆盖查询中删除、降权、同库单本失效与跨库同摘要。另用干净导出副本运行，未计入后端总数 |

首轮后端测试误继承浏览器测试服务的 `VOICE_ENABLED=false`，导致 17 项语音测试失败。移除该进程变量后，在相同提交重跑语音专项（31 项通过）和全套。两轮日志均保留。

## 质量边界与交接

- 005 使用脚本模型验证业务行为。本人历史 Trace 的旧授权标记可见性留给 008 复核。
- 006 合入前已验证[全量建库与重启引用](2026-12-23-016-embedding-reload.md)。独立复审使用真实 Ollama 与测试实例副本，私有分路命中 F30022 第 909 页，降权后私有命中归零，共享分路仍可按规则返回。权限过滤仅处理 SDK 已返回的候选。
- [冻结四组对照](2026-12-23-013-embedding-benchmark.md)中，public-v2 可答搜索的摘录支持数为 frozen_rrf 0/24、fusion 9/24。其他划分仍有退步。保持未配置时的规则检索，生产配置不动。新留出仍待独立复核，回答质量留给 010。
- 本次合入后未重建向量索引、重跑在线四组或调用真实生成模型。未接入生产业务库和工业遥测库。

## 本机归档

相对项目根目录，归档位于 `../TuAgent-assets/reports/batch-b/`，仅本机保存。三个开发目录共复制 203 个文件，逐项与源文件比对 SHA256。完整实例的应用库和手册索引库均通过 SQLite 完整性检查。复跑时复制实例到独立目录。

| 目录 | 内容 |
|---|---|
| `005-web-evaluation/` | 6 个文件，含专项、关联与全量日志 |
| `007-evidence-selection/` | 49 个文件，含 `build/selection/` 的逐题数据、原清单和分析脚本 |
| `006-embedding-runtime/` | 148 个文件，含 `build/full.glffES/` 的数据库、PDF、向量索引，`build/four.aWtI4i/` 的正式四组报告和 `build/review.zW9VRG/` 的复验材料。中断的 `four.9el0ab` 不参与结论 |
| `review-6DjsCZGW/`、`recheck-gIywkI1f/` | 合入前独立审查与整改复验，保留原清单 |
| `integration-2026-12-23/` | 合入后测试日志、脚本回放、规则复跑、对比与校验记录 |

在批次 B 归档根目录执行 `sha256sum -c SHA256SUMS` 校验整批。冻结资产继续位于 `../TuAgent-assets/manual-eval/`，仅按 004 原清单核对 PDF、SQLite、NPZ 和两份留出文件的摘要。未用手册留出草案评测或调参。

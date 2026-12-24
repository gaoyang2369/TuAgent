# 009 工作台断流确认与幂等重试 · 独立复审与集成验收

[009 交接](../../progress/2026-12-23-009-run-retry.md) · [原始基线](2026-12-23-023-run-baseline.md) · [开发验收](2026-12-23-024-run-retry.md) · [008 集成验收](2026-12-23-022-session-history-integration.md)

**验收通过，保留一项界面限制。** [PR #12](https://github.com/gaoyang2369/TuAgent/pull/12) 从 `b261519` 合入五个提交。主线 `7a7575b0c3a08209f842848b6afad5f881636486` 与复审提交 `873e6b6` 文件树一致。改动限于工作台、前端请求控制、测试与文档。复用现有后端幂等协议和 008 历史刷新，无数据库迁移、新依赖或自动重试队列。

## 断流与账目复核

在隔离副本上以 Chromium、临时 FastAPI、SQLite、脚本模型和合成数据复验。浏览器拦截控制请求是否送达及哪些 SSE 帧到达页面。对照实际落库结果和模型调用次数。提问与续跑使用各自独立的临时库。

| 情形 | 观察结果 |
|---|---|
| 已结算后丢弃整个响应 | 提问与续跑各由用户同键重试一次，均命中重放。每页保留 1 问、1 答、2 条工具记录，编辑中的新草稿保留 |
| 首次请求未送达 | 两条路径各尝试 2 次，实际送达 1 次。手动刷新未提交，明确重试时才首次执行。重载后账目不变 |
| 已结算但移除终帧 | 两条路径各只提交 1 次。页面凭运行号和历史确认，重载前后各有 1 条回答，账目不变 |
| 后台暂停在归档后，首包丢失 | 同键重试返回 409 SESSION_BUSY 和原运行号。手工读取确认运行中，不再显示重试或续跑。测试端取消后刷新才可续跑 |
| 005 断流、重启和重放 | 归档检查点为 5 条消息、1 条归档、10 Token。重放无增量。新键续跑新增 1 条消息、1 条 Trace 和 5 Token |

同键重放前后，提问组始终为 3 次模型调用、6 条消息、1 条 Trace、1 条归档。续跑组含前序取消操作，始终为 4 次调用、6 条消息、2 条 Trace、1 条归档。两组各自累计 15 Token、估算 0.000210 美元，重放增量均为零。

### 已知限制与复现

首包丢失且已有工具记录时，工作台尚无运行号，无法认定历史中的运行属于本次请求。[历史视图](../../../frontend/src/lib/conversationView.ts)会把缺少最终回答的记录标为中断。[工作台](../../../frontend/src/pages/WorkspacePage.tsx)可能同时显示“尚未确认”“分析已中断”和“继续生成”。

独立点击“继续生成”后，运行中的会话返回 409 SESSION_BUSY。原运行仍在执行，保持 3 次模型调用、5 条消息、1 条 Trace、1 条归档、10 Token 和估算 0.000140 美元。未观察到自动重发、额外扣量或取消原运行。本次保留该提示问题，后续可在未确认时避免断言中断，并明确区分续跑和重试。

## 回归与归档

- 按[工作树指南](../../architecture/2026-12-23-004-batch-c-worktrees.md)与开发验收的命令复跑。SDK 248、后端 201、Vitest 295、Playwright 50 项通过，仓库源码与后端 Ruff、类型检查、Lint、构建通过。保留已有依赖警告和前端分块体积提示。
- 合入后复验前端单测 87 项、浏览器 6 项、后端 9 项，均通过。对应命令如下，使用上述隔离环境与已验证的同一份前端构建。

```bash
(cd frontend && npm run test -- src/api/__tests__/sse.test.ts src/api/__tests__/client.test.ts src/lib/__tests__/runControl.test.ts src/lib/__tests__/conversationView.test.ts src/components/__tests__/run-controls.test.tsx)
bash build/e2e.sh --grep '009 run recovery|paged history preserves|continue without opening earlier pages'
python -m pytest -q backend/tests/test_{checkpoint_and_idempotency,web_evaluation}.py
```

本机归档位于 `../TuAgent-assets/reports/batch-c/`。其中 `009-run-retry/` 保留与原工作树逐项比对的 81 份文件、独立复验脚本和日志，复跑方法见其 README。原始开发清单 26 项，开发与复审归档清单 103 项。`integration-009/` 保留主线复验日志。总清单含归档清单本身，共 107 项，SHA256 为 `71ca2bcdd02125c6a0ece442d3d982ecfed648a165fcfe247cbaad168d8a2499`。

```bash
cd ../TuAgent-assets/reports/batch-c/ &&
sha256sum --quiet -c 009-SHA256SUMS &&
(cd 009-run-retry && sha256sum --quiet -c SHA256SUMS SOURCES.sha256 build/SHA256SUMS)
```

批次 C 已集成。未验证真实供应商账单、生产代理断连、MySQL、多实例争用和现场语音。010 尚未启动，真实模型授权、预算和独立留出集待另行核对。

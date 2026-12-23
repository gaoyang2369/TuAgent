# 批次 C 立项文档检查 · 2026-12-23

[工作树与会话指南](../../architecture/2026-12-23-004-batch-c-worktrees.md) · [008](../../progress/2026-12-23-008-session-history.md) · [009](../../progress/2026-12-23-009-run-retry.md)

本机与远端 main 均为 `3284042`。在独立文档工作树核对仓库外 `TuAgent-planning-2026-12-23` 草案、[阶段依赖](../../intent/2026-12-23-001-quality-review.md)、[批次 B 验收](../quality/2026-12-23-018-batch-b-integration.md)和以下代码。仅验证立项条件，未执行开发、性能测量或故障注入。

| 检查 | 结果与决策 |
|---|---|
| [历史加载](../../../backend/app/services/session_service.py)与[工作台](../../../frontend/src/pages/WorkspacePage.tsx) | 首次打开、正常结算、人工刷新三处读取完整详情。reset 清空消息与计数，序号可复用。008 一并验证旧响应失效和继续生成 |
| [写入检查点](../../../backend/app/services/runtime_service.py)与[003 恢复约束](../../progress/2026-12-23-003-context-projection.md) | 已有增量落盘和全量恢复。先测分页和请求前准备成本，保留完整授权历史。额外检查点待实测决定 |
| [005 撤权用例](../quality/2026-12-23-012-web-evaluation.md)与[Trace 详情](../../../backend/app/api/v1/traces.py) | 原测试约束引文和跨账号访问，历史设备标记仍需明确策略。008 补契约与撤权回归 |
| [SSE 客户端](../../../frontend/src/api/sse.ts)与[运行契约](../../architecture/2026-11-30-004-api-sessions-runs.md) | 客户端未传键，后端支持同键重放，未命中时可启动新运行。009 先只读核对，再由用户确认重试。008 交付的历史合并逻辑是前置依赖 |

## 文档验证

检查计划与进度配对、编号、索引、本地链接、两段指令的分支与目录。用 `bash -n` 检查指南和计划中的 Bash 片段，解析内嵌 Python，核对测试文件和现有脚本入口。检查暂存范围与 `git diff --cached --check`。010 按原规划留在批次 D。

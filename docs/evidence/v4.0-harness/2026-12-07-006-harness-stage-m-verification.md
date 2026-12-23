# Stage M 模型退避、流式背压与运行配额验收

[v4.0 Harness · 任务进度](../../progress/2026-12-07-001-harness-engineering.md) · `9f44b5c`

2026-12-07 在 Windows PowerShell 使用离线模型、临时 SQLite 业务库和 Chromium 验收。SDK 新增 5 项测试，后端新增 7 项测试，覆盖模型重试、准入、重放、金额结算与迁移往返。

## 验证结果

| 工作目录 | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| 根目录 | `python -m unittest discover -s tests -v` | 0 | 180 项通过 |
| 根目录 | `python -m tests.diagnosis_eval.runner --mode offline-smoke` | 0 | 20/20，pass@1 与 pass^1 均为 100% |
| 根目录 | `ruff check .` | 0 | All checks passed |
| `backend/` | `.venv/Scripts/pytest -v` | 0 | 128 项通过 |
| `backend/` | `.venv/Scripts/ruff check .` | 0 | All checks passed |
| `frontend/` | `npm test` | 0 | 22 个文件，205 项通过 |
| `frontend/` | `npm run typecheck`、`npm run lint`、`npm run build` | 各 0 | 类型检查、ESLint 和生产构建通过 |
| `frontend/` | `npm run test:e2e` | 0 | 26 项通过，含生产构建代理到独立 FastAPI 实例的健康检查 |

## 重试与流式交付

- 对同一模型请求注入 429、超时、成功三次结果。两次全抖动上界分别为 0.5 秒与 1 秒；429 提供 3 秒 Retry-After 时按 3 秒等待。每次尝试的流均关闭。主模型连续三次瞬态失败时只调用备用模型一次，Trace 记录其模型名。400、401 与协议异常直接返回。运行截止时间及显式取消均可中断长退避。[SDK 重试测试](../../../tests/test_resilient_provider.py)
- 模型已发出一段文字后发生 503，SDK 只交付该分片一次，返回 `model_stream_incomplete`。显式续跑可以从已提交历史完成。Web 工厂关闭底层客户端的内置重试，由 SDK 统一控制尝试次数。[模型适配器](../../../src/tuagent/providers/resilient.py) · [Web 工厂](../../../backend/app/services/agent_factory.py)
- 暂停读取容量为 3 的 SSE 队列，连续发送 1,000 个文本分片并发送工具结束和规划更新。实时积压保持在 3 帧，记录一次告警。恢复读取后收到工具结束、规划更新、两份归档、错误和终态。容量为 1 的 HTTP 重放测试也保留了原最终文本、归档 ID 和用量。[背压与准入测试](../../../backend/tests/test_rate_limit_and_quota.py)

## 配额、隔离与账务

- 全局并发为 2、用户覆盖为 1 时，同用户第二个会话收到 `429 RATE_LIMITED`，另一用户仍可启动；两人均在运行时达到全局限制。取消后可再次启动。滚动 60 秒窗口在边界释放名额，失败的准入预留可退回；限流响应含 `Retry-After`。
- 测试价目为每百万输入 10 USD、输出 20 USD。两个已提交轮次累计 6 输入、4 输出，运行中的估算费用为 **0.000140 USD**。该用户日限额为 0.0001 USD 时，新会话收到 `429 QUOTA_EXCEEDED`，另一用户的用量为 0。第三轮结算后总量为 15 Token、**0.000210 USD**。Trace 与管理员汇总一致，同键重放沿用原费用。
- 用户接口按已认证用户查询。普通用户读取管理汇总或修改配额收到 403；管理员可以部分修改或用 `null` 恢复默认。启用金额限额而模型缺少价目时，新运行收到 `503 MODEL_PRICE_UNAVAILABLE`。计费日按 Run 开始时的 UTC 日期归属，已获准运行可在后续检查点越过当日限额。[API 契约](../../architecture/2026-11-30-009-api-contract.md) · [配置模板](../../../backend/.env.example)

## 迁移与部署边界

Alembic 在临时业务库从 `0002` 自动生成 `0003`。测试用旧 Trace 执行 `0002 → 0003 → 0002 → 0003`，原有 37 Token 保留，升级后旧记录费用为 0，降级移除配额表和费用列，再次升级后外键检查为空。`alembic check` 等价调用未发现待生成变更。另以 MySQL 方言离线生成升降级 DDL，核对金额精度、无符号并发上限、毫秒时间戳和级联外键。[迁移脚本](../../../backend/alembic/versions/0003_quotas_and_cost.py)

静态核对 46 个 SDK Python 文件的导入边界，根基础依赖仍为 `pydantic>=2,<3`。Compose 配置包含全部 7 个新增环境键。此次验收未调用外部模型、真实 MySQL 或 dcma。部署前需将目标应用业务库迁至 `0003`，按实际合同设置模型单价。并发与频率限制仍按单 Worker 运行。

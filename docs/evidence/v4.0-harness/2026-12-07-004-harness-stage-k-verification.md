# Stage K 检查点、恢复与幂等重放验收

[v4.0 Harness · 任务进度](../../progress/2026-12-07-001-harness-engineering.md) · `746eca4`

2026-12-07 在 Windows PowerShell 使用离线模型、SDK 工具与临时 SQLite 业务库执行。测试覆盖运行中的可见状态、启动对账、续跑及 HTTP 重放。业务库迁移版本为 `0002`。

## 全量回归

| 目录 | 实测命令 | 退出码 | 结果 |
|---|---|---:|---|
| 仓库根目录 | `python -m unittest discover -s tests -v` | 0 | 164 项通过，18.783 s |
| 仓库根目录 | `ruff check .` | 0 | All checks passed |
| `backend/` | `.venv\Scripts\pytest -v` | 0 | 119 项通过，28.16 s |
| `backend/` | `.venv\Scripts\ruff check .` | 0 | All checks passed |

## 断点前后的可观测结果

在模型准备进入第三轮时暂停它。此时第二轮的 `submit_diagnosis_record` 已获接受，原 HTTP 请求仍在等待。读取会话和 Trace，再用 SQLite backup 复制已提交的数据库。对副本启动独立 FastAPI lifespan，由它执行启动对账。原实例随后在自己的数据库中清理测试运行。[后端恢复与幂等测试](../../../backend/tests/test_checkpoint_and_idempotency.py)

| 观察点 | 结果 |
|---|---|
| 第二轮提交后 | 5 条消息、1 份归档、10 Token。Trace 为 `running`，记录 2 轮、2 个工具调用；检查点时间、心跳与 Worker ID 均已写入 |
| 新实例启动 | 原 Trace 为 `failed / process_interrupted`，带结束时间，保留 10 Token。原键回放返回相同 run_id、归档与可续跑状态 |
| 首次 `POST /continue` | 模型仅调用 1 次，输入含原有 5 条消息。新最终回复的 seq_no 为 6，会话总量为 13 Token |
| 使用相同续跑键重试 | 返回原续跑 run_id 和最终回复。消息序号仍为 1～6，归档 ID 和总用量保持一致 |

同键运行中重试返回 `409 SESSION_BUSY` 及所属 run_id。改变 prompt、覆盖参数或在 runs 与 continue 之间复用键返回 `409 IDEMPOTENCY_CONFLICT`。同一用户的不同会话、不同用户各自的会话可以使用同名键。跨用户访问原会话返回 404。还验证了 CORS 预检、非法键拒绝及后续运行完成后重放较早运行。

## 事务与取消边界

- SDK 新增 4 项测试，覆盖两轮消息切片、逐轮与累计用量、已配对回执、取消时的 `outcome_unknown / not_started`、超时补齐、回调提交期间的取消，以及回调异常以 `checkpoint_error` 结束后继续运行。[SDK 检查点测试](../../../tests/test_checkpoint.py)
- 归档插入触发数据库错误时，失败轮的消息和归档一起回滚。已提交的首轮仍有 3 条消息和 5 Token，终态报告 `persistence_error` 并允许续跑。该断言取代旧的整次运行回滚预期。[事务回归测试](../../../backend/tests/test_conversations.py)
- 同一运行两轮复用同一 submit 调用 ID 时，两条已接受的工具回执均保留，数据库及正常 SSE 各出现一份归档。重放使用当前用户仍可访问的消息与归档。正常流保留在结算时发送归档通知的顺序。

## 迁移与部署范围

用 Alembic 从已迁移至 `0001` 的临时 SQLite 库生成修订。除全量测试外，通过 `backend/.venv/Scripts/python` 调用 Alembic `command.upgrade`、`command.downgrade` 直接执行以下往返，退出 0。

| 操作 | 实际修订 | SQLite 外键检查 |
|---|---|---|
| `upgrade head` | `0002` | 0 条异常 |
| `downgrade 0001` | `0001` | 0 条异常 |
| `upgrade head` | `0002` | 0 条异常 |

带历史 Trace 的回归另行核对旧行在升级和降级后保留、新键初始为 NULL，以及联合索引的列序。MySQL 方言离线生成了双向 DDL，核对了毫秒时间精度、区分大小写的键、两个唯一索引及降级删除的六列。[可回滚迁移](../../../backend/alembic/versions/0002_checkpoint_and_idempotency.py)

本次未连接真实 MySQL、dcma 或外网模型。部署时先将目标业务库升级至 `0002`，再以单 ASGI Worker 启动。恢复范围是最近已提交的完整轮次，首轮检查点之前的进程中断可能需要重新提问；已经提交最终回复的会话可直接读取该回复。[API 契约](../../architecture/2026-11-30-009-api-contract.md) · [表结构](../../architecture/2026-11-30-002-database-schema.md)

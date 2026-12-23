# Phase 2 验证记录

[Web 平台 Phase 0～5 · 任务进度](../../../progress/2026-11-30-001-web-platform.md) · `d9cd5ad`

2026-12-01，Windows / Python 3.13.13。后端通过 ASGI 接口验证，临时 SQLite 业务库由首版 Alembic 迁移创建。

| 仓库根目录下执行的命令 | 结果 |
|---|---|
| `pytest backend/tests -v`（后端虚拟环境） | 31 项通过，其中 11 项覆盖 Phase 2 |
| `ruff check backend`（后端虚拟环境） | 通过 |
| `python -m unittest discover -s tests`（SDK 环境） | 125 项通过 |
| `ruff check .`（SDK 环境） | 通过 |

## MySQL 实库迁移

本次执行 `Test-Path -LiteralPath backend/.env` 返回 `False`。按任务指定的迁移条件跳过远端 DDL。8 张业务表与远端 Alembic 版本 `0001` 尚待实库验证。上次成功选库和健康检查的结果见 [Phase 1 验证记录](../phase-1/2026-12-01-001-phase-1-verification.md)。

## 会话、SSE 与事务

- 会话创建和局部更新验证设备源与时间窗组合。详情按序号恢复 SDK 历史，保留原始工具参数、回执内容、错误码与 JSON 详情。分页、标题过滤、重置、软删除及 DELETE 跨域预检均已验证。
- 离线 ModelProvider 驱动真实 SDK Agent。模拟遥测工具提供固定回执，SDK 的 `submit_diagnosis_record` 对证据引用执行核验。正确引用产生诊断记录，错误引用被拒绝。
- 一次成功运行的 SSE 顺序为 `run_start`，两轮工具调用（每轮含开始、工具声明、工具起止、轮次结束），一轮文本增量，随后 `diagnosis_record` 与 `run_end`。同一 UUID 贯穿 SSE、消息与 Trace；此次归档 6 条消息、3 轮、2 次工具调用，累计 15 个 Token。测试还核对了归档检索、详情、Markdown 导出与删除。
- 活跃运行期间，发起新运行、重置或续跑返回 `409 SESSION_BUSY`。中止和软归档均能终止真实 SDK 循环，Trace 状态为 `cancelled`。未归档的会话可从已结算历史续跑。另覆盖 provider 失败与轮次耗尽的终态。
- 在 ASGI 2.3 和 2.4 下，测试均在工具执行期间收到 SSE 心跳后注入 `http.disconnect`。后台持久化了用户消息、助手调用、工具错误回执及 Trace，随后释放会话锁。测试心跳间隔为 1 秒，应用默认 15 秒。
- 在临时业务库注入诊断记录插入错误，结算事务整体回滚，消息数、Token 和诊断归档均无部分写入。Trace 标记为失败，再次运行成功。
- 用户 B 查询、修改、重置、归档或运行用户 A 的会话，或尝试中止 A 的运行、访问 Trace、读取、导出及删除 A 的记录，均返回 404。列表和累计 Token 按用户隔离。

## 真实模型联调

通过 FastAPI 注册临时工程师账号，建立模拟 G120 会话，向 `POST /api/v1/sessions/{session_id}/runs` 发送一条缺少现场观测的演练请求。模型使用配置的 DeepSeek 服务，业务库使用临时 SQLite。

| 回读项 | 实测值 |
|---|---|
| 模型与终态 | `deepseek-chat`，`completed` |
| 轮次与工具 | 3 轮，两次 `load_skill`，一次 `submit_diagnosis_record` |
| 归档 | 7 条消息、1 条 Trace、1 份已核验的证据不足诊断记录 |
| 用量 | 24,177 个 Token，Trace 含 3 个轮次的耗时明细 |

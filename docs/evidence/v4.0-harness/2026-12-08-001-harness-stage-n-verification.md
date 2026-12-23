# Stage N 脱敏回放、请求追踪与运行指标验收

[v4.0 Harness · 任务进度](../../progress/2026-12-07-001-harness-engineering.md) · `55cddb1`

2026-12-08 在 Windows PowerShell 完成离线验收。模型使用脚本提供者，业务数据库使用临时 SQLite，遥测耗时与超时使用只读接口替身。

| 工作目录 | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| 仓库根目录 | `python -m unittest discover -s tests -v` | 0 | 184 项通过 |
| 仓库根目录 | `python -m tests.diagnosis_eval.runner --mode offline-smoke` | 0 | 20/20，dev 11 题、holdout 9 题，pass@1 和 pass^1 均为 100% |
| 仓库根目录 | `ruff check .` | 0 | All checks passed |
| `backend/` | `.venv/Scripts/pytest -v` | 0 | 134 项通过 |
| `backend/` | `.venv/Scripts/ruff check .` | 0 | All checks passed |
| 仓库根目录 | `backend/.venv/Scripts/python.exe deploy/validate_config.py` | 0 | 核对 31 个后端环境键、四条告警规则、Nginx 配置和 Docker 构建上下文 |

## 模型调用与回放

- 测试时钟在上下文转换环节推进 10 秒。发送压缩消息后第 125 毫秒收到首个文本分片，第 500 毫秒结束。SDK 回调及 Trace 均记录 TTFT 125 ms、模型耗时 500 ms、分片数 2。仅返回终态回复时也记录 TTFT，空流和首包前异常则保留 null。[SDK 测试](../../../tests/test_model_exchange.py)
- 关闭钩子时未调用哈希或消息脱敏函数。默认 Web 运行结束后，临时存储下没有 traces 目录。开启后，测试直接解压三轮 gzip JSONL，核对消息角色、工具回执、回复和运行 ID，并检查 JWT、配置密钥、含空格的口令和数据库 URI 口令均已移除。另在 SDK 校验嵌套凭证脱敏和原始工具参数保留。[回放集成测试](../../../backend/tests/test_observability.py)
- 本人和管理员读到与文件一致的三轮记录。其他工程师、关闭录制后读取、文件过期三种情况均返回 404，匿名返回 401。路径生成拒绝含父目录的标识，过期扫描删除测试文件。部署默认保留 7 天，可调整。[回放服务](../../../backend/app/services/flight_recorder.py)

## 请求、指标与迁移

- 两个用户并发运行时，请求 ID 在响应头和各自 Trace 中一致。有效 traceparent 写入对应的 32 位 Trace ID，非法请求 ID 重新生成，全零父 Span ID 被忽略。运行结束的 JSON 日志含同一请求、用户、会话与运行标识。[请求及日志测试](../../../backend/tests/test_observability.py)
- 抓取接口对匿名和无效令牌返回 401，普通用户 JWT 返回 403。管理员和已配置的抓取令牌均可读取。暂停模型时活跃数为 1，取消并结算后归零。另一次三轮运行加同键重放仅计一次完成、三次首包、两次工具执行、9 个输入和 6 个输出 Token，按测试价目合计 0.000210 USD。首包前取消的轮次计入模型耗时。[指标集成测试](../../../backend/tests/test_observability.py)
- 查询替身在首行后报告 `query_timeout`，快照建连、samples 读取和超时各计一次。告警模板含失败率超过 10%、模型轮次 P95 超过 30 秒、五分钟内至少三次遥测查询超时、24 小时估算费用超过示例预算 100 USD。[告警规则](../../../deploy/alerts.yml)
- 带旧 Trace 的临时库完成两次 `0003 → 0004 → 0003`。升级后两列为 NULL，降级后旧记录及外键完整。全量迁移测试另外覆盖从 base 升至 head、降级和 MySQL 离线 DDL。已核对前三个迁移无差异。[迁移脚本](../../../backend/alembic/versions/0004_observability_trace_ids.py)

静态检查覆盖 47 个 SDK Python 文件的导入边界。根基础依赖仍仅为 `pydantic>=2,<3`，Prometheus 客户端安装于后端。此次验收未连接生产业务库、真实模型或 dcma，也未启动 Docker 或 Prometheus 实例。告警采用模板阈值，运行指标按单 Worker 进程累计。

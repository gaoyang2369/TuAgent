# TuAgent v4.0 Agent Harness 工程化升级实施计划

[任务进度与验收](../progress/2026-12-07-001-harness-engineering.md) · [计划索引](../progress/README.md)

> **关联技术规范**：[TuAgent v4.0 Agent Harness 工程化升级技术规范](../architecture/2026-12-07-001-harness-engineering-spec.md)
>
> **关联决策记录**：[ADR-011](../product/2026-12-07-001-adr-011-harness.md)
>
> **拆阶段原则**：延续既有 Stage A～I 节奏，拆分为 **Stage J ～ Stage O** 共 6 个独立可验证、可原子提交、可按优先级随时收口的阶段。严守 `src/tuagent/` 单向依赖与零重依赖红线、`dcma` 严格只读红线及多用户防 IDOR 隔离红线。

---

## 阶段总览与排期建议

| 阶段 | 优先级 | 目标 | 核心改动范围 | 建议节奏 |
|---|---|---|---|---|
| **Stage J** | **P0（首选）** | 端到端诊断基准评估框架（冻结任务集、工具轨迹与证据评分、质量×成本联合回归） | `tests/diagnosis_eval/`、`docs/evidence/v4.0-harness/2026-12-07-003-harness-stage-j-verification.md` | 第 1 批交付 |
| **Stage K** | **P0（核心）** | Turn 级增量检查点落盘、启动孤儿对账续跑、跨请求 `Idempotency-Key` 防重 | `src/tuagent/loop.py`、`agent.py`、`backend/alembic/versions/0002_*`、`backend/app/models/tables.py`、`runtime_service.py`、`api/v1/runs.py`、`main.py` | 第 1 批交付 |
| **Stage L** | **P1（高价值）** | Token 精确窗口预算与分级上下文压缩、SDK 单 Run Token 硬上限、用户隔离历史归档检索工具 | `src/tuagent/context.py`、`loop.py`、`diagnosis/runner.py`、`backend/app/services/history_tool.py`、`agent_factory.py` | 第 2 批交付 |
| **Stage M** | **P1（高价值）** | 模型 429/5xx 弹性退避、有界 SSE 队列、全局/用户并发速率限流、模型价目与日配额治理 | `src/tuagent/providers/resilient.py`、`backend/alembic/versions/0003_*`、`backend/app/services/quota_service.py`、`rate_limit.py`、`run_events.py`、`api/v1/users.py` | 第 2 批交付 |
| **Stage N** | **P1（运维）** | `X-Request-Id`/W3C `traceparent` 结构化日志、TTFT 埋点、Opt-in Flight Recorder 脱敏回放、Prometheus `/metrics` 与告警规则 | `src/tuagent/trace.py`、`loop.py`、`backend/app/core/logging.py`、`services/metrics.py`、`flight_recorder.py`、`api/v1/metrics.py`、`deploy/alerts.yml` | 第 3 批交付 |
| **Stage O** | **P2（扩容/验收）** | 多 Worker 扩展协议（`SessionLockBackend` + MySQL `SKIP LOCKED` 建库队列 + 可选 Redis 适配）、Prompt/模型配置级灰度、压测与灾备演练脚本 | `backend/alembic/versions/<新修订号>_*`、`backend/app/services/coordination.py`、`canary.py`、`manual_jobs.py`、`deploy/load_test.py`、`deploy/backup_restore.ps1` | 第 3 批交付（按需） |

> **收敛建议**：如果时间和精力有限，优先完成 **Stage J + Stage K + Stage L + Stage M**（P0 + 核心 P1），即可覆盖评估闭环、崩溃自愈、幂等、长会话 Token 控制与费用限流 80%+ 的工程价值；Stage N 与 Stage O 按上线与面试展示需求顺序推进。

---

## Stage J（P0）：端到端诊断基准评估框架

### J.1 目标
建立面向整次工业诊断的固定冻结任务集与自动化评分流水线，填补当前只有手册检索盲测（`tests/manual_eval/`）而缺少端到端诊断质量与成本定量对照的空白。

### J.2 任务拆解
- 创建 `tests/diagnosis_eval/protocol_v1.json`：冻结协议版本、必选指标口径、A/B 回归门禁阈值（如 `pass_rate` 不得下降、`forbidden_tool_violation_rate` 不得上升、`p95_duration_ms` 与 `estimated_cost_usd` 增幅预警）。
- 创建 `tests/diagnosis_eval/fixtures/`：构造确定性离线遥测数据源（覆盖 F30002 母线过压、F07011 超温+A07910 前兆、F07900 堵转、正常平稳设备及缺失时段）与小型冻结手册测试索引，确保离线零外网即可 100% 复现。
- 创建 `tests/diagnosis_eval/tasks_v1.json`：编写 18～24 道分层任务（含 `dev` / `holdout` 划分），覆盖单故障取证归档、仅计数查询（禁用 7 天 health 扫表）、6 章节图表报告、正常设备巡检、缺设备澄清、困难负例拒答与纯手册知识问答。
- 创建 `tests/diagnosis_eval/pricing.py` 与 `scorer.py`：实现轨迹评分（必选工具召回、禁用工具违例、重复错误率）、证据/数值/页码/归档状态核验、文案净化检查（无内部表名/仿真字样/原始毫秒数）以及 Token 估算费用核算。
- 创建 `tests/diagnosis_eval/runner.py`：支持 `--mode offline-smoke`（离线脚本模型烟测，纳入 `unittest` 验证）与 `--mode live --model <name> --trials 3 --compare <baseline>`（真实模型多轮 `pass@1` / `pass^k` 与 A/B 对比输出 JSON + Markdown 汇总）。
- 新增单元测试 `tests/test_diagnosis_eval.py`，确保评分器、负例判定、门禁比较与离线烟测全通过。

### J.3 验收标准

```powershell
python -m unittest discover -s tests -v
python -m tests.diagnosis_eval.runner --mode offline-smoke
ruff check .
```
- 无新增根 `pyproject.toml` 依赖；不触碰真实 `dcma` 与 `backend/`、`frontend/`。
- 归档本阶段验收记录，更新对应任务并本地提交。

---

## Stage K（P0）：Turn 级增量检查点、崩溃自愈与跨请求幂等

### K.1 目标
消除进程异常退出导致的多轮取证全丢与 `running` 僵尸 Trace 问题，支持崩进程后从最近已完成轮次精确 `continue`；同时为运行与续跑接口增加 `Idempotency-Key` 跨请求防重。

### K.2 任务拆解
- **SDK 扩展（`src/tuagent/loop.py`、`src/tuagent/agent.py`、`src/tuagent/__init__.py`）**：
  - 定义 `TurnCheckpoint` 数据类与可选异步回调 `on_checkpoint: TurnCheckpointHook | None = None`。
  - 每轮完成 `AssistantMessage` + 已结算 `ToolResultMessage` 提交后触发 `on_checkpoint`，确保检查点时刻的历史满足合法配对不变式。
  - 补充单元测试 `tests/test_checkpoint.py`（正常多轮、取消补齐 `outcome_unknown` 后检查点、回调异常收敛为 `checkpoint_error`）。
- **数据库迁移（`backend/alembic/versions/0002_checkpoint_and_idempotency.py`、`backend/app/models/tables.py`）**：
  - `run_traces` 增加 `idempotency_key`、`request_fingerprint`、`last_checkpoint_at`、`heartbeat_at`、`worker_id` 及联合唯一约束 `uk_traces_user_session_idem (user_id, session_id, idempotency_key)` 与索引 `idx_traces_status_heartbeat`。
  - `diagnosis_records` 增加 `source_tool_call_id` 及唯一索引 `uk_diag_run_tool_call (run_id, source_tool_call_id)`。
  - 严禁修改 `0001_initial_schema.py`，验证 `upgrade head` 与 `downgrade 0001` 往返无误。
- **后端增量落盘、启动对账与幂等重放（`backend/app/services/runtime_service.py`、`backend/app/api/v1/runs.py`、`backend/app/main.py`）**：
  - `execute()` 注册 `on_checkpoint`，逐轮原子写入新增 `messages`、更新 `sessions`/`run_traces` 快照并去重入库已接受的 `DiagnosisRecord`；`settle()` 仅落盘未持久化的尾部与终态。
  - `main.py` lifespan 启动时调用 `reconcile_orphaned_runs()`，将遗留 `running` Trace 收敛为 `status="failed", error_code="process_interrupted"`。
  - `POST /runs` 与 `POST /continue` 读取可选 `Idempotency-Key`（CORS `allow_headers` 放行），同 key 同指纹已结束直接重放合成 SSE（`replayed=true`），同 key 异指纹返回 `409 IDEMPOTENCY_CONFLICT`。
  - 补充后端测试 `backend/tests/test_checkpoint_and_idempotency.py`（模拟中途进程崩溃后对账 + `continue` 续跑无重复消息、幂等重放不二次调模型、跨用户不冲突、指纹冲突 409）。
- 同步更新 `docs/architecture/2026-11-30-002-database-schema.md` 与 `docs/architecture/2026-11-30-009-api-contract.md`。

### K.3 验收标准

```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 归档本阶段验收记录，更新对应任务并本地提交。

---

## Stage L（P1）：Token 精确窗口预算、分级压缩与只读历史归档检索

### L.1 目标
将粗糙的字符截断升级为包含 `system_prompt` + `tools` Schema 预算与 `ModelUsage` 动态校准的分级 Token 压缩器，补齐单 Run Token 硬上限，并以强隔离的只读归档检索工具提供可核验的跨会话历史参考。

### L.2 任务拆解
- **Token 预算与分级压缩器（`src/tuagent/context.py`、`src/tuagent/loop.py`、`src/tuagent/diagnosis/runner.py`）**：
  - 实现零外部依赖的 `estimate_tokens()`（CJK/ASCII/JSON 区分）与支持注入外部 `token_counter` 的 `TokenBudgetCompactor`。
  - 将 `system_prompt` 与 `tools` 声明计入预算；`_RunLoop` 收到 `ModelUsage.prompt_tokens` 后反馈校准系数。
  - 实现 Level 1（JSON 回执结构化元摘要提取，保留 `load_skill` 与最新 `update_plan`）、Level 2（折叠极早期轮次并附防幻觉重查提示）、Level 3（硬上限兜底裁剪）；严守只变换模型投影、不修改原始 `agent.history`。
  - 在 `Agent` / `_RunLoop` 新增可选 `max_total_tokens: int | None`，超限时返回 `error_code="token_budget_exceeded"`。
  - 保留旧 `compact_tool_results` 公共导出兼容既有单测；补充 `tests/test_token_budget.py`。
- **跨会话只读历史归档检索工具（`backend/app/services/history_tool.py`、`backend/app/services/agent_factory.py`）**：
  - 在 Web 端注册只读工具 `search_diagnosis_history(table_name?, primary_code?, limit=5)`，强制 `WHERE user_id == current_user.id` 仅查已核验的 `diagnosis_records`，返回结构化摘要与“仅作历史参考”标注。
  - 补充 `backend/tests/test_history_tool.py`（重点验证防 IDOR 跨用户隔离、空结果与设备别名展示）。

### L.3 验收标准

```powershell
python -m unittest discover -s tests -v
python -m tests.diagnosis_eval.runner --mode offline-smoke
ruff check .
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 根 `pyproject.toml` 基础依赖保持仅 `pydantic>=2,<3`。证据写入 `docs/evidence/v4.0-harness/2026-12-07-005-harness-stage-l-verification.md` 并原子提交。

---

## Stage M（P1）：弹性退避、有界 SSE 队列、限流与成本配额治理

### M.1 目标
补齐模型 429/5xx 弹性恢复、后端慢连接内存背压、全局/单用户并发与速率护栏，以及模型定价与每日 Token/金额配额管理。

### M.2 任务拆解
- **SDK 弹性模型包装器（`src/tuagent/providers/resilient.py`）**：
  - 实现 `ResilientModelProvider`：仅在首包 `ModelTextDelta` 之前对 429/5xx/连接超时执行 Full-Jitter 指数退避（遵守 `Retry-After` 与取消信号），支持可选 `fallback_provider`；流已产出分片后禁止透明重试。
  - 补充 `tests/test_resilient_provider.py`。
- **有界 SSE 队列与速率/并发限流（`backend/app/services/run_events.py`、`rate_limit.py`、`runtime_service.py`、`core/config.py`）**：
  - `RunEvents.queue` 改为有界队列（默认 `maxsize=512`），满队保护内存并优先投递终态/归档/错误事件。
  - 落地 `RateLimiterBackend` 协议与默认内存实现（全局并发、单用户并发、单用户 RPM），超限返回 `429 RATE_LIMITED` + `Retry-After`。
- **模型定价、配额表与管理 API（`backend/alembic/versions/0003_quotas_and_cost.py`、`quota_service.py`、`api/v1/users.py`）**：
  - `run_traces` 增加 `estimated_cost_usd`；新增 `user_quotas` 表。
  - `start_run` 前核验日 Token/金额配额，超限返回 `429 QUOTA_EXCEEDED`。
  - 新增 `GET /api/v1/users/me/quota`、`GET /api/v1/admin/usage/summary`、`PATCH /api/v1/admin/users/{user_id}/quota`（严格 RBAC 校验）。
  - 补充 `backend/tests/test_rate_limit_and_quota.py`；同步 `backend/.env.example` 与 `docs/architecture/2026-11-30-009-api-contract.md`。

### M.3 验收标准

同 Stage K 验收命令全部通过，新增测试覆盖 429 退避、首包后不重试、背压不卡死、配额超限与管理员 RBAC 拦截；证据写入 `docs/evidence/v4.0-harness/2026-12-07-006-harness-stage-m-verification.md` 并原子提交。

---

## Stage N（P1）：Flight Recorder 脱敏回放、请求追踪与服务指标告警

### N.1 目标
打通 `X-Request-Id` / `traceparent` 与结构化 JSON 日志、补充 LLM 首字延迟（TTFT）与可选脱敏请求回放、暴露 `/metrics` 与 Prometheus 告警规则模板。

### N.2 任务拆解
- **SDK TTFT 与 `on_model_exchange` 钩子（`src/tuagent/trace.py`、`loop.py`、`agent.py`）**：
  - `_Turn` 新增 `ttft_ms`、`model_duration_ms`、`stream_chunks`；新增默认关闭的 `on_model_exchange` 回调以捕获每轮压缩后精确 `ModelRequest` 与终态摘要。
- **后端结构化日志、请求追踪与 Flight Recorder（`backend/app/core/logging.py`、`flight_recorder.py`、`main.py`、`api/v1/traces.py`）**：
  - 增加 `RequestContextMiddleware`（生成/透传 `X-Request-Id` 与 `traceparent`，绑定 `contextvars`）；`run_traces` 落库 `request_id`、`trace_id`。
  - 实现 `ENABLE_RUN_FLIGHT_RECORDER` 控制的 gzip JSONL 脱敏快照写入（`storage/traces/{user_id}/{run_id}.jsonl.gz`）与 `GET /api/v1/runs/{run_id}/replay`（严格 owner/admin 权限）。
- **Prometheus `/metrics` 与告警规则（`backend/app/services/metrics.py`、`api/v1/metrics.py`、`deploy/alerts.yml`）**：
  - 记录活跃 run、状态/错误码分布、LLM TTFT/耗时、工具耗时、遥测建连/查询耗时、Token 与估算费用；鉴权保护 `GET /api/v1/metrics`。
  - 编写 `deploy/alerts.yml` 告警规则模板与 `backend/tests/test_observability.py`。

### N.3 验收标准
核心与后端全套测试和 Ruff 通过；确认默认关闭 Flight Recorder 时无额外磁盘写入、开启后回放内容无明文密钥且非归属普通用户访问返回 404/403；证据写入 `docs/evidence/v4.0-harness/2026-12-08-001-harness-stage-n-verification.md` 并原子提交。

---

## Stage O（P2，按需暂缓）：多 Worker 扩展抽象、配置级灰度与生产验收演练

> 本阶段暂缓。开始前核对应用库当前迁移头，修订 `0005` 已用于设备分配。

### O.1 目标
解除多实例扩容的架构紧耦合，提供面向 Prompt/模型迭代的配置级灰度与自动回退，并交付可复现的多用户压测与灾备恢复演练脚本。

### O.2 任务拆解
- **协调与队列抽象（`backend/alembic/versions/<新修订号>_worker_leases_and_canary.py`、`backend/app/services/coordination.py`、`manual_jobs.py`）**：
  - 抽离 `SessionLockBackend`（内置 `InProcessSessionLock`、`MySQLSessionLeaseLock`，可选 `RedisSessionLock` 扩展位）。
  - 为 `manual_jobs` 增加 `worker_id`、`locked_until`、`attempt_count`，支持基于数据库租约的任务认领与超时重试（MySQL 8 使用 `SKIP LOCKED`，SQLite 测试环境平滑兼容）。
- **Prompt/模型配置级灰度（`backend/app/services/canary.py`、`agent_factory.py`）**：
  - 支持按 `user_id` 确定性哈希分流与白名单，将 `config_version` 落库 `run_traces`；内置滑动窗口失败率阈值自动回退至 `baseline`。
- **生产验收演练脚本（`deploy/load_test.py`、`deploy/backup_restore.ps1`、`docs/architecture/2026-12-01-001-deployment.md`）**：
  - 编写可配置并发的混合压测脚本（SSE + `/telemetry/overview` + `/manuals`）与 `tuagent_app` + `storage/` 备份恢复校验脚本。
  - 在本机执行离线多用户压测验收，在有 Docker 的主机补充容器运行态与恢复实测记录。

### O.3 验收标准
核心与后端全套测试、Ruff 及 `deploy/validate_config.py` 全通过；压测脚本跑通并输出延迟/错误率/内存基线；证据写入 `docs/evidence/v4.0-harness/` 下独立的日期编号报告 并原子提交。

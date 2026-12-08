# TuAgent v4.0 Agent Harness 工程化升级技术规范

> **状态**：设计冻结（待分阶段实施）
>
> **关联决策**：[ADR-011](../product/product-decisions.md#adr-011v40-agent-harness-工程化升级--务实分级取舍端到端评测增量检查点与治理闭环)
>
> **实施计划**：[harness-engineering-plan.md](../plans/harness-engineering-plan.md)（Stage J ～ Stage O）
>
> **现状基线**：基于 [agent-harness-walkthrough.md](./agent-harness-walkthrough.md) 梳理的六个工程维度与当前源码基线（`dd3b197`）。

---

## 1. 现状审计与六维工程取舍矩阵

TuAgent 现有 Harness 已具备异步状态机循环（`src/tuagent/loop.py`）、只读并行工具调度与错误短路、16 KiB 工具视图裁剪与字符级旧回执压缩、结构化证据硬核验（`DiagnosisRecord`）、SSE 流式推送与 `abort`/`continue`、以及检索层盲测基准（`tests/manual_eval/`）。

对照六个生产级 Harness 缺口，结合 TuAgent **“SINAMICS G120 只读工业诊断工作台”** 的产品定位与工程边界，逐项给出取舍结论：

| 维度 | 缺口明细 | 源码现状定位 | 实施判定 | 目标阶段 | 核心理由 |
|---|---|---|---|---|---|
| **1. 工具调用** | 跨请求幂等键 | `backend/app/api/v1/runs.py`、`runtime_service.py` 仅有运行期 `409 SESSION_BUSY` | **要做（P0）** | Stage K | 防止前端双击、网络重传导致重复扣费与重复归档 |
| **1. 工具调用** | 外部副作用补偿（Saga）、工具级人工审批后恢复（HITL） | `dcma` 为严格只读库，无 PLC 写入/工单创建工具 | **明确不做（暂缓）** | — | 严守只读安全红线，无真实写工具时不引入死代码审批状态机；仅保留工具风险元数据扩展位 |
| **2. 上下文** | 精确 Token 窗口预算与自适应压缩 | `src/tuagent/context.py` 仅按字符数截断旧回执，忽略 `system_prompt` 与 `tools` Schema | **要做（P1）** | Stage L | 真实 7 轮单次运行已达 155,203 累计 Token，须防止长会话超窗与高额重复输入成本 |
| **2. 上下文** | 跨会话长期记忆 | 已有同会话持久化与手册检索 | **改造落地（P1）** | Stage L | 工业诊断严禁注入不可核验的 LLM 自由偏好记忆；改为受 `user_id` 隔离的**只读历史归档检索工具** `search_diagnosis_history` |
| **3. 规划执行** | 持久化逐步检查点、进程崩溃后精确续跑 | `runtime_service.py` 仅在 run 结束 `settle()` 一次性落盘，崩进程丢全部中间轮次且留 `running` 僵尸 Trace | **要做（P0）** | Stage K | 解决进程重启/OOM 导致多轮取证白费与僵尸任务卡死的核心可靠性短板 |
| **3. 规划执行** | 步骤依赖调度（DAG）、通用撤销（Undo） | `update_plan` 为快照声明，`loop.py` 自适应调度 | **明确不做** | — | 故障排查具有强探索性，硬编排 DAG 破坏 Pi Agent 适应性；只读工具无通用撤销语义 |
| **4. 效果评估** | 整次诊断固定任务集、工具选择标注、多模型对照、质量与成本联合回归 | 仅有 `tests/manual_eval/`（检索层）与 `tests/fakes.py`（脚本单测） | **必做（P0）** | Stage J | 最高 ROI 缺口；无端到端固定基准就无法量化验证 Prompt/Skills/模型迭代是否回归 |
| **5. 运行监控** | 精确模型请求与分片回放、服务指标与告警 | `TraceRecorder` 仅记跨度不含压缩后请求原文；无 `/metrics` 与 TTFT | **要做（P1）** | Stage N | 解决“模型为何选错工具/幻觉”的排障盲区，补齐 TTFT、错误率、遥测建连耗时可观测性 |
| **5. 运行监控** | 全套跨服务分布式追踪（Jaeger/Tempo） | 单体 FastAPI + MySQL | **轻量替代（P1）** | Stage N | 先落地 `X-Request-Id` / W3C `traceparent` + 结构化 JSON 日志 + `/metrics`，避免重型采集栈运维负担 |
| **6. 部署上线** | 全局限流、模型退避、有界队列、金额/Token 配额 | `RunEvents.queue` 无界；无并发/速率限制、无 429 协调退避、无费用硬上限 | **要做（P1）** | Stage M | 单实例上线也必需的防刷、防 OOM、防天价账单护栏 |
| **6. 部署上线** | 分布式会话锁与任务队列、配置灰度、容器/压测/灾备验收 | 内存锁 `ActiveRunRegistry` 与 `ManualJobRunner`；缺压测/恢复脚本与 Docker 实测 | **分层落地（P2）** | Stage O | 抽离存储/锁协议（默认 MySQL 租约队列 + 可选 Redis）；做应用内 Prompt/模型配置灰度；补齐压测与灾备脚本 |

---

## 2. 总体目标架构与 Monorepo 边界

升级后的 Harness 仍严格遵守 `AGENTS.md` 单向依赖红线：**`frontend/` → `backend/` → `src/tuagent/`**，核心 SDK 保持基础依赖仅 `pydantic>=2,<3`，工业遥测库 `dcma` 保持绝对只读。

```mermaid
flowchart TB
    subgraph Client["前端与调用方"]
        FE["React 工作台 / 监控页\n(携带 Idempotency-Key / X-Request-Id)"]
        OPS["运维与评测 CLI\n(diagnosis_eval / load_test / Prometheus)"]
    end

    subgraph Backend["backend/ FastAPI 平台层 (读写 tuagent_app)"]
        MW["请求中间件\nX-Request-Id / traceparent / 结构化日志"]
        RL["治理护栏\n速率限制 · 并发配额 · 每日 Token/金额预算"]
        IDEM["幂等与锁层\nIdempotency-Key · SessionLockBackend"]
        RT["Runtime Orchestrator\nTurn 级检查点落盘 · 启动孤儿对账 · 有界 SSE 队列"]
        CANARY["配置灰度路由\nPrompt/Model Profile 分流与错误率自动回退"]
        OBS["可观测性层\nFlight Recorder 脱敏快照 · /metrics 指标"]
        JOB["ManualJobQueue\nMySQL SKIP LOCKED 租约 / 可选 Redis"]
    end

    subgraph SDK["src/tuagent/ 核心运行时 SDK (零 Web 依赖)"]
        LOOP["_RunLoop 增强\nTurn 提交回调 · 单 Run Token 硬上限 · TTFT 统计"]
        CTX["TokenBudgetContextTransform\n含 System+Tools 预算 · Usage 校准 · 分级压缩"]
        PROV["ResilientModelProvider\n429/5xx 指数退避 · 可选备用模型降级"]
        TOOLS["只读取证工具 + 核验器\n遥测 / 手册 / 规划 / 历史档案检索"]
    end

    subgraph Storage["双数据源隔离"]
        APPDB[("tuagent_app (MySQL 读写)\nmessages · run_traces · quotas · jobs")]
        DCMA[("dcma (MySQL 严格只读)\n工业遥测表")]
        FS["storage/ 本地卷\nPDF · 隔离索引 · 脱敏回放快照"]
    end

    FE --> MW --> RL --> IDEM --> RT
    OPS --> OBS
    RT --> CANARY --> LOOP
    LOOP --> CTX
    LOOP --> PROV
    LOOP --> TOOLS
    RT --> APPDB
    JOB --> APPDB
    OBS --> FS
    TOOLS --> DCMA
```

---

## 3. 核心模块详细技术设计

### 3.1 模块一：端到端诊断基准评估框架（Stage J · P0）

**定位**：参照仓库已有的 `tests/manual_eval/` 严谨评测范式，在仓库新增 `tests/diagnosis_eval/`，将“单次人工验收”升级为**可复现、可量化、可阻断回归的端到端诊断评测流水线**。

#### 3.1.1 目录与资产结构
```text
tests/diagnosis_eval/
├── protocol_v1.json          # 冻结评测协议（版本号、指标定义、回归门槛、定价表）
├── tasks_v1.json             # 18～24 道端到端诊断任务集（含输入、设备、固定时窗、标准断言）
├── fixtures/                 # 确定性离线遥测快照（JSON/SQLite）与复用冻结手册索引配置
├── pricing.py                # 可配置模型单价表（USD / CNY per 1M input/output tokens）
├── scorer.py                 # 确定性多维打分器（轨迹 + 证据 + 核验 + 文本规则）
├── runner.py                 # CLI 入口：offline-smoke（离线脚本模型）与 live（真实模型多轮对照）
└── baseline_offline.json     # 离线基线结果（供 CI 回归核对）
```

#### 3.1.2 任务集覆盖矩阵（`tasks_v1.json`）
每道任务声明唯一 `task_id`、`category`、`split`（`dev` / `holdout`）、`prompt`、`default_source`、`window`、`expected_outcome`，覆盖 6 类核心工业场景：
1. **单故障取证与精确归档（F30002 / F07011 / F07900）**：校验是否定位到 `latest_confirmed_trigger`、触发时刻/行 ID/母线电压或电机温度精确值、同码手册原因引文页码，以及 `submit_diagnosis_record` 是否 `accepted`。
2. **仅计数/事件明细查询**：校验模型直接调用 `find_code_events`，**禁止**浪费调用 7 天 `summarize_device_health`（工具选择负向惩罚）。
3. **运行状态 6 章节图表报告（24h / 7d）**：校验 `summarize_device_health` 单次扫表无截断、输出合法 ```` ```chart ```` JSON 且图表数据点严格来源于回执、正文不含内部表名/仿真字样/原始毫秒数。
4. **正常设备巡检**：校验无故障时如实报告平稳运行，不编造故障码。
5. **缺设备歧义澄清**：无默认设备且问题未指明设备时，校验模型主动简短询问目标设备，**禁止**盲扫全部 4 台设备。
6. **困难负例与纯手册问答**：查询手册中不存在的故障码或遥测覆盖外时段，校验模型拒绝编造（`insufficient_evidence` 或如实声明缺失）；纯手册原理问答禁止无故读取遥测库。

#### 3.1.3 多维联合评分指标
| 维度 | 核心指标 | 计算方式 |
|---|---|---|
| **任务结果质量** | `pass@1`、`pass^k`（默认 `k=3` 稳定性） | 单题全部必选断言通过计 1，多轮实测评估真实模型方差 |
| **工具选择准确率** | `required_tool_recall`、`forbidden_tool_violation_rate`、`redundant_error_rate` | 核对必选工具是否被调用、禁用/低效工具是否被误调、无效参数错误占比 |
| **事实与证据一致性** | `numeric_accuracy`、`citation_accuracy`、`record_accept_rate`、`clean_tone_rate` | 物理量误差容差、手册页码/文档号匹配、归档 `accepted` 率、零内部表名/免责套话泄露 |
| **效率与成本** | `median_turns`、`p95_duration_ms`、`total_tokens`、`estimated_cost_usd` | 聚合 `TraceRecorder` 与 `ModelUsage`，结合 `pricing.py` 输出单题及整套成本 |

#### 3.1.4 回归比较与门禁
支持命令：
```powershell
# 离线烟测（零外网、零费用，纳入常规回归）
python -m tests.diagnosis_eval.runner --mode offline-smoke

# 真实模型多轮基准评测与 A/B 对照
python -m tests.diagnosis_eval.runner --mode live --model deepseek-chat --trials 3 --out docs/evidence/v4.0-harness/eval-run.json --compare baseline.json
```
A/B 对比自动计算 `Δpass_rate`、`Δforbidden_tool_rate`、`Δp95_ms`、`Δcost_usd`，超出协议退化阈值时返回非零退出码。

---

### 3.2 模块二：Turn 级增量检查点、崩溃自愈与跨请求幂等（Stage K · P0）

**现状痛点**：
1. `backend/app/services/runtime_service.py` 在 `execute()` 全部完成后才调用 `settle()` 批量写 `messages` 与更新 `run_traces`。若第 6 轮进程被杀或重启，前 5 轮取证完全丢失，且 `run_traces.status` 永久停留在 `running`。
2. `POST /api/v1/sessions/{session_id}/runs` 缺乏跨请求幂等键，网络抖动重传可能在新 run 刚结束时二次触发完全相同的诊断与重复 `DiagnosisRecord`。

#### 3.2.1 SDK 最小扩展（`src/tuagent/loop.py` & `agent.py`）
不引入任何数据库或异步存储依赖，仅增加一个**可选异步检查点钩子**：
```python
TurnCheckpointHook: TypeAlias = Callable[[TurnCheckpoint], Awaitable[None]]

@dataclass(frozen=True, slots=True)
class TurnCheckpoint:
    run_id: str
    turn: int
    committed_messages: tuple[Message, ...]   # 本轮新提交的切片（含首轮 UserMessage + AssistantMessage + 已结算 ToolResultMessage）
    total_history_len: int
    turn_usage: ModelUsage | None
    cumulative_usage: ModelUsage | None
    tool_calls_in_turn: int
```
调用时机：在 `_RunLoop._run_turn()` 中，每当一轮的 `AssistantMessage` 及其全部 `ToolResultMessage`（含取消/超时补齐的 `outcome_unknown` / `not_started` / `run_timeout`）提交进 `self._history` 后、进入下一轮模型请求前触发 `await on_checkpoint(checkpoint)`。
- **不变式保证**：每次检查点落盘后的历史切片**永远满足 `_can_continue(history) == True` 或已达终态回复**，绝不写入悬空未配对的 `tool_calls`。
- 若 `on_checkpoint` 抛异常，记为 `checkpoint_error` 并安全终止本轮，不破坏已有历史。

#### 3.2.2 后端增量落盘与崩溃对账（`backend/app/services/runtime_service.py`）
1. **增量写入**：
   - `start_run` 仅记录初始 `previous_count = len(history)` 与 `persisted_count = len(history)`。
   - 收到 `TurnCheckpoint` 时，在短数据库事务内仅插入 `run.agent.history[run.persisted_count : checkpoint.total_history_len]` 到 `messages`（`seq_no` 严格从 `persisted_count + 1` 递增），同步更新 `sessions.message_count`、`sessions.last_message_at`、`run_traces.turns_count`、`run_traces.tool_calls_count`、`run_traces.input_tokens/output_tokens/total_tokens`、`run_traces.last_checkpoint_at`、`run_traces.heartbeat_at`，并即时提取新出现的 `accepted` `DiagnosisRecord`（去重条件：`run_id` + `tool_call_id` 唯一）。
   - 更新内存 `run.persisted_count = checkpoint.total_history_len`。
   - 最终 `settle()` 仅落盘尚未持久化的尾部消息（如有）、写完整 `spans_json` 与终态 `status`/`finished_at`，彻底避免重复写消息。
2. **启动孤儿对账（Startup Orphan Reconciliation）**：
   - 在 `backend/app/main.py` 的 `lifespan` 启动阶段（引擎就绪后、`yield` 前）执行 `reconcile_orphaned_runs(app.state.sessions)`：
   - 查找所有 `run_traces.status == 'running'`（单实例模式下全量为遗留孤儿；多实例模式下按 `worker_id` 或 `heartbeat_at < now - lease_ttl` 判定），将其统一更新为 `status='failed', error_code='process_interrupted', finished_at=utc_now()`。
   - 用户刷新会话后，前端可见前 N 轮已落盘的工具回执与规划进度，并因历史末尾为合法已结算批次，可直接点击 **继续诊断（`POST /continue`）** 从断点续跑。

#### 3.2.3 跨请求幂等键（`Idempotency-Key`）
- **接口约定**：`POST /api/v1/sessions/{session_id}/runs` 与 `POST /api/v1/sessions/{session_id}/continue` 支持可选请求头 `Idempotency-Key`（长度 1..128，ASCII 安全字符；CORS `allow_headers` 同步放行 `Idempotency-Key`）。
- **数据约束**：`run_traces` 新增可空列 `idempotency_key VARCHAR(128)` 与 `request_fingerprint CHAR(64)`，建立唯一约束 `uk_traces_user_session_idem (user_id, session_id, idempotency_key)`（MySQL/SQLite 允许多个 `NULL`，不传该头时行为 100% 向后兼容）。
- **重放语义**：
  1. 相同 `(user_id, session_id, idempotency_key)` + **相同请求指纹**（`sha256(normalized prompt + overrides)`）：
     - 若原 run 仍在运行中 → 返回 `409 SESSION_BUSY`（并在响应细节附带原 `run_id` 以便客户端感知）。
     - 若原 run 已结束 → **不重复调用模型**，返回 `200 text/event-stream` 合成短重放流（`run_start` 带 `replayed=true` + 原最终助手消息 `text_delta` + 已归档 `diagnosis_record` + `run_end`），零额外 Token 消耗、零重复归档。
  2. 相同 `idempotency_key` 但 **请求指纹不同** → 返回 `409 IDEMPOTENCY_CONFLICT`，拒绝误用幂等键。

---

### 3.3 模块三：Token 精确窗口预算、分级上下文压缩与可验证历史检索（Stage L · P1）

#### 3.3.1 Token 预算估算与分级压缩（`src/tuagent/context.py`）
**核心约束**：
1. `src/tuagent/` 基础依赖不得新增 `tiktoken` 或任何外部包；采用**内置轻量估算器 + 可插拔 `token_counter` 协议**。
2. 仅变换发给模型的 `ModelRequest.messages` 投影，**绝不修改 `agent.history` 原始记录**，确保 `submit_diagnosis_record` 的证据核验链 100% 完整。
3. 必须把 `system_prompt` 和 `tools` JSON Schema 的 Token 占用计入总预算！

**设计接口**：
- 扩展 `ContextTransform` 兼容旧签名，同时支持读取上下文元信息（或通过新增 `ContextBudget` / 增强 `ModelRequest` 侧预算器）：
  - 为保持 `ContextTransform` 100% 向后兼容，在 `src/tuagent/context.py` 新增 `TokenBudgetCompactor`（实现上下文预算管理）与 `estimate_tokens(text: str) -> int`：
    - 内置估算规则：CJK 字符约 `1.3` token/char（保守向上取整，防止低估爆窗），ASCII 字母数字约 `0.3` token/char，JSON 标点/空白约 `0.5` token/char，每条消息加固定协议帧开销（`+4` tokens），每个 `ToolCall` 加名称与 JSON 参数开销。
    - **实测动态校准**：`_RunLoop` 在每次收到 `ModelUsage.prompt_tokens` 后，可向支持校准的 compactor 反馈 `(estimated_prompt_tokens, actual_prompt_tokens)`，动态维护平滑校准系数 `ratio ∈ [0.7, 1.8]`，让后续轮次估算误差收敛至 ±10% 以内！
- **三级压缩阶梯**（假设模型窗口 `max_context_tokens = 64_000`，预留回复 `reserve_output_tokens = 4_096`，触发软阈值 `trigger_ratio = 0.72`，目标水位 `target_ratio = 0.55`）：
  - **Level 0（未超阈值）**：原样发送。
  - **Level 1（结构化压缩早期工具回执）**：保留最近 `keep_recent_turns`（默认 4）个工具批次完整不变，始终保留 `load_skill` 与最近一次成功的 `update_plan`。对更早的 JSON 工具回执优先做**结构化摘要提取**（保留 `status`、`table_name`、`requested_range`、`counts`、已命中 `codes`/`pages` 等元键，丢弃冗长明细数组），而非机械截取前 4000 字符；非 JSON 回执退化为截断并附 `[compacted: original X chars (~Y tokens)]`。
  - **Level 2（折叠极早期对话轮次）**：若 Level 1 后仍超目标水位，将最早的多轮（保留最近 `keep_recent_user_turns=2` 轮完整交互）折叠为一条结构化系统/用户摘要块，并附强制纪律提示：`[历史轮次已压缩，如需引用已折叠回执中的具体数值或原文，请重新调用对应只读工具核实]`。
  - **Level 3（硬保护兜底）**：若单条超大回执仍逼近硬上限，按预算精确裁剪最旧非受保护回执，确保请求不会因超窗直接被供应商 400 拒绝。

#### 3.3.2 SDK 单 Run Token 硬上限（`src/tuagent/loop.py`）
- `Agent` 与 `_RunLoop` 新增可选参数 `max_total_tokens: int | None = None`。
- 每轮收到 `ModelUsage` 并累加到 `self._usage` 后、进入下一轮工具/模型调用前检查：若 `self._usage.total_tokens >= self._max_total_tokens`，优雅收敛并终止，返回 `RunResult(status="failed", error_code="token_budget_exceeded")`（或在已有最终回答时正常结束），同时在 `TraceRecorder` 准确记录错误码。

#### 3.3.3 可验证的跨会话历史归档检索工具（替代“自由长期记忆”）
- **不采用**“从聊天中用 LLM 自动抽取用户偏好写入 Prompt”的方案（工业诊断场景极易引入幻觉与跨设备污染）。
- 在 `backend/app/services/` 新增工厂装配的只读工具 `search_diagnosis_history`（仅 Web 后端按需注册，不破坏 `src/tuagent/` 独立性）：
  - **输入参数**：`table_name: TableName | None`、`primary_code: str | None`、`limit: int = 5`（1..10）。
  - **强隔离校验**：强制 `WHERE diagnosis_records.user_id == current_user.id`（绝不跨用户泄露）。
  - **返回内容**：仅返回已通过硬核验的过往 `DiagnosisRecord` 结构化摘要（`record_id`、`created_at_beijing`、`device_name`、`primary_code`、`subject_type`、`summary`、`requested_range_beijing`），明确标注“历史归档仅供参考，当前结论须以本次遥测取证为准”。

---

### 3.4 模块四：限流、模型弹性退避、有界 SSE 队列与成本配额（Stage M · P1）

#### 3.4.1 模型弹性重试与备用降级（`src/tuagent/providers/`）
- 新增可组合装饰器 `ResilientModelProvider`（遵循 `ModelProvider` 协议，零外部依赖）：
  - 仅在**尚未向调用方产出任何 `ModelTextDelta` 之前**捕获可重试错误（HTTP 429、500/502/503/504、连接超时），执行带全抖动（Full Jitter）的指数退避（默认最多重试 2 次，遵循 `Retry-After` 响应头，且严格受 `asyncio.CancelledError` 与 `_RunLoop` deadline 约束）。
  - 若流已开始产出增量后中断，**禁止透明重试**（防止重复拼字），交由上层按 `model_stream_incomplete` 处理并支持 `continue_run`。
  - 支持配置可选 `fallback_provider`（如主模型持续 429/5xx 熔断时，在首包前切换备用模型并在 `ModelReply` / Trace 元数据记录实际命中模型）。

#### 3.4.2 后端限流与有界 SSE 队列（`backend/app/services/`）
1. **有界 SSE 队列与背压保护**：
   - 将 `RunEvents.queue = asyncio.Queue()` 改为 `asyncio.Queue(maxsize=settings.sse_queue_maxsize)`（默认 `512`）。
   - 高频事件（`text_delta`）满队时尝试合并缓冲或记录丢帧告警；关键生命周期事件（`tool_end`、`plan_update`、`diagnosis_record`、`error`、`run_end`）优先保底投递，防止慢浏览器连接拖垮服务端内存。
2. **并发与频率护栏**：
   - `RateLimiterBackend` 协议（默认内存滑动窗口 + 进程并发信号量，Stage O 支持切换 Redis）：
     - 全局最大并发运行数 `max_concurrent_runs`（默认 20）。
     - 单用户最大并发运行数 `max_user_concurrent_runs`（默认 2）。
     - 单用户每分钟启动上限 `runs_per_minute_per_user`（默认 10）。
     - 超限时统一返回 `429 RATE_LIMITED` + `Retry-After` 响应头。

#### 3.4.3 模型价目表与用户 Token/金额配额
- `Settings` 新增可配置定价字典（`MODEL_PRICING_JSON`，含各模型每百万输入/输出单价 USD）及默认日配额（`DEFAULT_USER_DAILY_TOKENS`，默认 `500_000`；`DEFAULT_USER_DAILY_COST_USD`，默认 `0` 表示按 Token 控制，可配正数启用金额上限）。
- `users` 或独立 `user_quotas` 表支持管理员按用户覆盖每日 Token/金额限额。
- `run_traces` 新增 `estimated_cost_usd DECIMAL(12, 6)`（由结算/检查点自动核算）。
- 每次 `start_run` 前在 Service 层校验当日 UTC/北京时间窗口内该用户已完成+进行中运行累计用量；超限返回 `429 QUOTA_EXCEEDED`。
- 管理后台 API 新增 `GET /api/v1/admin/usage/summary`（按日/按用户/按模型聚合 Token 与估算费用）与 `PATCH /api/v1/admin/users/{user_id}/quota`。

---

### 3.5 模块五：Flight Recorder 脱敏回放、请求追踪与可观测性指标（Stage N · P1）

#### 3.5.1 全链路请求关联与结构化日志
- `backend/app/main.py` 新增 `RequestContextMiddleware`：
  - 读取或生成 `X-Request-Id`（UUIDv4）与可选 W3C `traceparent`（提取 32 位 `trace_id`），绑定 `contextvars` 并在响应头回传 `X-Request-Id`。
  - 统一输出 JSON 结构化日志（`timestamp`、`level`、`request_id`、`trace_id`、`user_id`、`session_id`、`run_id`、`event`、`duration_ms`、`error_code`），严禁日志打印 JWT、密码、`llm_api_key` 或数据库口令。
  - `run_traces` 持久化 `request_id` 与 `trace_id`，一键串起 Nginx 访问日志、FastAPI 应用日志与数据库 Trace。

#### 3.5.2 TTFT 埋点与 Opt-in Flight Recorder（精确请求回放）
- **SDK 扩展**：
  - `RunEvent` / `TraceRecorder` 的 `_Turn` 新增 `ttft_ms: float | None`（从发起 `provider.stream(request)` 到首个 `ModelTextDelta` 或 `ModelReply` 的毫秒耗时）与 `model_duration_ms`、`stream_chunks`。
  - 新增可选观察钩子 `on_model_exchange`（默认 `None`，零开销）：仅在显式开启时回调每轮脱敏后的 `ModelExchange(run_id, turn, system_prompt_sha256, request_messages, tools_count, reply_text, tool_calls, finish_reason, usage, ttft_ms, error_detail)`。
- **后端存储与回放**：
  - 由配置 `ENABLE_RUN_FLIGHT_RECORDER: bool = False`（默认关闭，支持按环境/管理员排障开启）控制。
  - 开启时写入受限本地目录 `storage/traces/{user_id}/{run_id}.jsonl.gz`（gzip 压缩，按保留天数自动清理，写前经脱敏过滤器剥离潜在敏感键值），不污染高频查询的 `run_traces` 表。
  - 提供受严格 RBAC 保护的只读回放接口：`GET /api/v1/runs/{run_id}/replay`（仅管理员或记录归属人可访问，未开启或文件已过期返回 `404`），支持运维人员离线复现“第 k 轮发给模型的完整压缩后上下文到底是什么”。

#### 3.5.3 Prometheus `/metrics` 与告警规则模板
- 新增轻量指标注册器（可零重型依赖或使用 `prometheus-client` 仅落入 `backend/pyproject.toml`，绝不进根 `pyproject.toml`），暴露 `GET /api/v1/metrics`（通过 `METRICS_TOKEN` Bearer 或内网/管理员鉴权保护，默认不向匿名公网开放）：
  - `tuagent_active_runs` (Gauge)
  - `tuagent_runs_total{status, error_code, model}` (Counter)
  - `tuagent_llm_ttft_seconds{model}` / `tuagent_llm_turn_duration_seconds{model}` (Histogram)
  - `tuagent_tool_duration_seconds{tool_name, is_error}` (Histogram)
  - `tuagent_telemetry_db_connect_seconds` / `tuagent_telemetry_query_seconds{op}` (Histogram — 直接监控 v3.2 发现的 `dcma` 建连 5.3s 长尾抖动！)
  - `tuagent_tokens_total{model, direction}` / `tuagent_estimated_cost_usd_total{model}` (Counter)
- 新增 `deploy/alerts.yml` 参考告警规则（运行失败率 > 10%、LLM P95 延迟 > 30s、`dcma` `query_timeout` 突发、单日费用速率异常）。

---

### 3.6 模块六：多 Worker 扩展抽象、配置级灰度与生产验收演练（Stage O · P2）

#### 3.6.1 分布式会话锁与任务队列抽象（向多 Worker 平滑演进）
1. **抽象接口层（`backend/app/services/coordination.py`）**：
   - `SessionLockBackend` Protocol：`acquire(session_id, owner_token, ttl_s)`、`renew(...)`、`release(...)`、`request_abort(run_id)`、`is_abort_requested(run_id)`。
   - **默认实现**：`InProcessSessionLock`（保持单机零外部依赖部署不变）。
   - **数据库/可选 Redis 实现**：`MySQLSessionLeaseLock`（基于 `run_traces.worker_id` + `heartbeat_at` 租约与 `abort_requested_at` 轮询信号）及可选 `RedisSessionLock`（`SET NX EX` + Pub/Sub 中止广播，仅在配置 `REDIS_URL` 时启用）。
2. **`manual_jobs` 租约化消费**：
   - 为 `manual_jobs` 增加 `worker_id`、`locked_until`、`attempt_count`，支持通过 MySQL 8 `SELECT ... FOR UPDATE SKIP LOCKED` 认领待建库任务与超时重领，摆脱纯内存 `self.tasks` 绑定，让多副本部署下 PDF 建库天然安全且不强制引入 Celery/RabbitMQ。

#### 3.6.2 应用内配置级灰度与自动回退（Prompt / Model Canary）
- 面向 AI Agent 最常变更的要素——**模型版本、Prompt 变体、检索参数**——实现轻量配置灰度（`backend/app/services/canary.py`）：
  - 通过环境变量/配置定义 `baseline` 与 `canary` Profile（如不同 `model_name` 或 `prompt_version`），支持按 `user_id` 哈希分流比例（`0..100%`）或白名单精准灰度。
  - 每次运行将命中的 `config_version` 写入 `run_traces.config_version`。
  - 滑动窗口健康哨兵：当 `canary` 近 N 次（如 20 次）运行的失败率或 `evidence_mismatch` 率高于阈值（如 `baseline + 15%` 且 `>= 25%`）时，自动熔断回退至 `baseline` 并记录结构化告警日志。

#### 3.6.3 生产验收演练工具包（`deploy/`）
补齐此前标记为待验证的工程验收资产：
- `deploy/load_test.py`：可配置并发用户数（如 10/25 并发）的长时混合压测脚本（模拟 SSE 对话 + `/telemetry/overview` 轮询 + `/manuals` 列表），输出 P50/P95/P99、错误率、内存增长趋势与泄漏检查（支持 mock LLM 与真实只读 `dcma` 两种模式）。
- `deploy/backup_restore.ps1`：一键备份 `tuagent_app` MySQL 逻辑转储 + `storage/` 归档并校验 SHA-256，以及向临时库恢复并核对 `alembic current` 与文件引用的演练脚本（严格不触碰 `dcma`）。
- `docs/architecture/deployment.md` 增量补充 Docker 主机运行态验收清单与多 Worker 启用指南。

---

## 4. 数据库增量迁移蓝图（Alembic `0002_harness_v4`）

> 严格仅作用于应用业务库 `tuagent_app`，**严禁对只读遥测库 `dcma` 执行任何 DDL/DML**。所有字段均提供兼容旧数据的默认值或可空约束，确保零停机平滑升级与可回滚 `downgrade()`。

| 表名 | 变更类型 | 新增列 / 索引 / 约束 | 用途 | 所属阶段 |
|---|---|---|---|---|
| `run_traces` | `ALTER TABLE` | `idempotency_key VARCHAR(128) NULL`、`request_fingerprint CHAR(64) NULL`、`last_checkpoint_at DATETIME(3) NULL`、`heartbeat_at DATETIME(3) NULL`、`worker_id VARCHAR(64) NULL`、`abort_requested_at DATETIME(3) NULL`、`request_id VARCHAR(64) NULL`、`trace_id VARCHAR(64) NULL`、`config_version VARCHAR(64) NOT NULL DEFAULT 'baseline'`、`estimated_cost_usd DECIMAL(12,6) NOT NULL DEFAULT 0`；唯一索引 `uk_traces_user_session_idem (user_id, session_id, idempotency_key)`；索引 `idx_traces_status_heartbeat (status, heartbeat_at)` | 幂等防重、Turn 级检查点与崩溃对账、成本核算、请求追踪、灰度版本归因 | Stage K / M / N / O |
| `diagnosis_records` | `ALTER TABLE` | `source_tool_call_id VARCHAR(128) NULL`；唯一索引 `uk_diag_run_tool_call (run_id, source_tool_call_id)` | 检查点增量提交时防止同一 `submit_diagnosis_record` 被重复归档 | Stage K |
| `user_quotas` | `CREATE TABLE` | `user_id CHAR(36) PK FK(users.id)`、`daily_token_limit BIGINT UNSIGNED NULL`、`daily_cost_limit_usd DECIMAL(10,4) NULL`、`max_concurrent_runs TINYINT UNSIGNED NULL`、`updated_at DATETIME(3)` | 单用户 Token/金额配额与并发覆盖（空值回落全局默认配置） | Stage M |
| `manual_jobs` | `ALTER TABLE` | `worker_id VARCHAR(64) NULL`、`locked_until DATETIME(3) NULL`、`attempt_count TINYINT UNSIGNED NOT NULL DEFAULT 0`；索引 `idx_manual_jobs_claim (status, locked_until)` | 支持 `SKIP LOCKED` 租约认领与崩进程后自动重试 | Stage O |

*(注：Stage K 可先提交 `0002_checkpoint_and_idempotency`，Stage M/O 按需递增 `0003`/`0004`，或在 Stage K 前统一规划为原子迁移；具体每阶段以实施计划为准，严禁改写已发布的 `0001_initial_schema.py`。)*

---

## 5. API 契约增量摘要

1. **运行与续跑（Stage K）**：
   - `POST /api/v1/sessions/{session_id}/runs`、`POST /api/v1/sessions/{session_id}/continue`：支持可选头 `Idempotency-Key`；响应头回传 `X-Request-Id`。
   - `run_start` SSE 载荷向后兼容新增可选字段：`replayed?: boolean`、`config_version?: string`。
   - 新增错误码：`IDEMPOTENCY_CONFLICT` (409)、`RATE_LIMITED` (429)、`QUOTA_EXCEEDED` (429)。
2. **回放与可观测性（Stage N）**：
   - `GET /api/v1/runs/{run_id}/replay`：需 JWT 鉴权，Service 层强制校验 `user_id == current_user.id`（或 `admin` 角色），返回脱敏后的逐轮请求/响应快照。
   - `GET /api/v1/metrics`：Prometheus 文本指标，强制 `METRICS_TOKEN` 或管理员鉴权，禁止匿名暴露。
3. **用量与配额管理（Stage M）**：
   - `GET /api/v1/users/me/quota`：返回当前用户当日已用 Token、估算费用与剩余配额。
   - `GET /api/v1/admin/usage/summary`（仅 `admin`）：按日/用户/模型汇总运行数、错误率、Token 与估算费用。
   - `PATCH /api/v1/admin/users/{user_id}/quota`（仅 `admin`）：更新指定用户的日 Token/金额/并发限额。

---

## 6. 安全、隔离与依赖红线检查表

实施 Stage J ～ Stage O 时，每个阶段验收均必须核对以下红线：
- [ ] **单向依赖红线**：`src/tuagent/` 不导入 `backend/` 或 `frontend/`；根目录 `pyproject.toml` 的基础 `dependencies` 保持仅 `["pydantic>=2,<3"]`。
- [ ] **只读遥测红线**：严禁对 `dcma` 执行任何建表、写表或修改配置操作；压测与评测默认优先使用离线 Fixture，连接真实 `dcma` 时仅走只读账号。
- [ ] **多用户防 IDOR 红线**：新增的 `search_diagnosis_history`、`replay`、`idempotency_key` 唯一键、`user_quotas` 与管理聚合接口均在 Service 层强制绑定 `current_user.id` 或显式校验 `role == "admin"`。
- [ ] **脱敏红线**：Flight Recorder、结构化日志、评测产物与 `/metrics` 标签严禁包含密码、JWT、`LLM_API_KEY`、`APP_DATABASE_URL`、或原始未脱敏用户凭证。
- [ ] **向后兼容红线**：现有 150 项核心测试、115 项后端测试、205 项前端测试与 25 项模拟 E2E 全部零回归；不传 `Idempotency-Key`、关闭 Flight Recorder、无 Redis 环境下系统 100% 正常启动运行。

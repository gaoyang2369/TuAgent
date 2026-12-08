# 03 · Agent Harness 工程化体系（评测、检查点、上下文预算与治理）

> **面试核心卖点**：大模型岗位最看重“**把 Demo 级 Agent 做成生产级系统**”的 **Harness Engineering（工程护栏体系）** 思维。TuAgent 在 v4.0（Stage J～N）和 v5.3 中系统性补齐了评测门禁、Turn 级检查点与幂等、自校准上下文预算、弹性退避与配额治理、以及可观测性回放，并且对“做什么 / 刻意不做什么”做出了清醒的架构取舍。

---

## 1. 什么是 Agent Harness？以及我们的务实取舍（ADR-011）

很多人把 Agent 工程等同于“写 Prompt + 接 Function Calling”，但真正上线后会迅速撞上 5 堵墙：
1. **改一版 Prompt 或换一个模型，怎么知道是变好了还是退化了？**（靠体感不行 → **Stage J 端到端基准与 A/B 门禁**）
2. **Agent 跑到第 4 轮进程崩溃了，或用户手抖双击提交了两次怎么办？**（末尾一次性落盘会丢全量进度 → **Stage K 增量检查点、崩溃自愈与幂等键**）
3. **长会话上下文越来越长，按字符数粗略截断经常爆窗，又不能毁掉核验历史怎么办？**（→ **Stage L 自校准三级 Token 预算压缩 + 跨会话只读历史检索**）
4. **上游模型偶发 429/502、前端消费慢撑爆 SSE 内存、单用户跑飞刷爆账单怎么办？**（→ **Stage M + v5.3 弹性退避、有界背压队列、限流与统一配额闭环**）
5. **用户说“转了半天没出报告”，怎么不泄露密钥的前提下精准复盘每一轮发给了模型什么？**（→ **Stage N 零内容 Trace、脱敏 gzip Flight Recorder 与 Prometheus 指标**）

### 面试极度加分的“刻意不做清单”（防过度设计）
在 [ADR-011](../product/product-decisions.md#adr-011v40-agent-harness-工程化升级--务实分级取舍端到端评测增量检查点与治理闭环) 中，我们明确划出 3 项 Out-of-Scope：
- **不做设备写入 Saga 补偿与工具级 HITL 审批挂起机**：当前定位严格只读 `dcma` 遥测库，没有任何写 PLC/改设备参数工具，不在无业务需求时写死代码状态机（仅留工具风险分级扩展位）。
- **不做强约束 DAG 步骤调度器**：工业排查高度探索性，下一步工具取决于上一步事件结果，硬 DAG 会削弱 Agent 自适应排查能力。
- **不上重型全链路 OTel/Jaeger 集群与 K8s**：在单仓库 Compose 形态下，用 `W3C traceparent + 结构化 JSON 日志 + Prometheus /metrics + 按需 gzip 回放` 即可满足排障闭环，避免运维成本喧宾夺主。

---

## 2. Stage J：端到端诊断基准与 A/B 退化门禁

代码位置：[tests/diagnosis_eval/](../../tests/diagnosis_eval/)（`tasks_v1.json`、`protocol_v1.json`、`runner.py`、`scorer.py`、`metrics.py`、`pricing.py`）。

### 2.1 冻结题集与防漂移设计
- **20 道端到端任务（`J01`～`J20`）**：严格划分 **`dev` 11 题（调优集）** 与 **`holdout` 9 题（留出验证集）**，覆盖 7 类真实场景：
  1. `archive`（3 题：F30002 过压、F07011 超温伴 A07910 前兆、F07900 堵转；同窗故意设两次触发，考察是否抓准 `latest_confirmed_trigger`、核对精确数值与同码引文并拿到 `accepted` 归档）；
  2. `count`（4 题：只问触发次数时，**禁用** `summarize_device_health` 和 `submit_diagnosis_record`，防止杀鸡用牛刀）；
  3. `report`（2 题：24h / 7d 六章节运行报告，验证单次扫表、3 组 ECharts JSON 图表数据与空桶 `null` 保留）；
  4. `normal`（2 题：正常巡检，不得臆造故障码）；
  5. `clarify`（2 题：未指定设备时须在 `≤160` 字内澄清，**0 次工具调用**，禁止盲扫 4 台设备）；
  6. `missing`（2 题：无采样覆盖窗口，必须拒答而非编造正常）；
  7. `unknown` & `manual`（5 题：未收录故障码显式拒答 + 纯手册问答禁用遥测读取）。
- **SHA-256 资产指纹**：对 `tasks_v1.json`、遥测快照、手册快照和价目表做 LF 归一化 SHA-256 冻结，确保 A/B 对比一定运行在完全一致的协议基线上。

### 2.2 14 项确定性评分指标与 4 项硬门禁
- **质量指标**：`pass_rate`、`pass@1`、`pass^k`（多轮稳定性，live 默认 `k=3`）、`required_tool_recall`、`forbidden_tool_violation_rate`、`redundant_error_rate`（`invalid_arguments / total_tool_calls`）、`numeric_accuracy`（容差 `1e-6`）、`citation_accuracy`（同码+同文档+逐字 cause 引文+精确页码集）、`record_accept_rate`、`clean_tone_rate`（正则拦截 `sim_*` / “模拟” / 免责腔 / 原始毫秒时间戳）。
- **效率与成本指标**：`median_turns`、`p95_duration_ms`、`total_tokens`、`estimated_cost_usd`（任一轮缺 usage 则整组费用置 `null`，绝不伪造低费用）。
- **4 项 CI/CLI 自动拦截门禁（任一触发即退出码 `1`）**：
  1. `pass_rate` 下降 `> 0`（零容忍退化）
  2. `forbidden_tool_violation_rate` 上升 `> 0`（零容忍越界调用）
  3. `p95_duration_ms` 增幅 `> max(150ms, 基线 50%)`
  4. `estimated_cost_usd` 增幅 `> 20%`
- **诚实边界**：离线烟测基线已验证 `20/20` 全通（含 4 项门禁边界及注入退化拦截单测）；`--mode live --trials 3 --compare` CLI 入口与 `pass@1`/`pass^k` 口径已完成本地替身验证，真实付费模型多轮方差跑分按需执行。

---

## 3. Stage K：Turn 级增量检查点、崩溃自愈与幂等重放

代码位置：[src/tuagent/loop.py](../../src/tuagent/loop.py)（`TurnCheckpoint`、`_checkpoint`）与 [backend/app/services/runtime_service.py](../../backend/app/services/runtime_service.py)。

```mermaid
sequenceDiagram
    participant Client as 前端 / 调用方
    participant API as POST /sessions/{id}/runs<br/>(带 Idempotency-Key)
    participant Reg as ActiveRunRegistry<br/>(会话锁 + 幂等指纹)
    participant Loop as SDK _RunLoop
    participant DB as MySQL 业务库

    Client->>API: 1. 携带 Idempotency-Key 发起诊断
    API->>Reg: 2. 计算 SHA-256 request_fingerprint 查重
    alt 已完成同键同指纹
        Reg-->>Client: 直接重放已落盘结果 (replayed=True，不调 LLM)
    else 同键不同指纹
        Reg-->>Client: 返回 409 IDEMPOTENCY_CONFLICT
    else 全新运行
        API->>DB: 3. 写入 status="running" 的 RunTrace + 幂等键
        loop 每个 Turn 结束后 (含 CancelledError 中断结算后)
            Loop->>DB: 4. asyncio.shield 护盾提交 TurnCheckpoint<br/>(增量 messages + 累计 Token/费用 + heartbeat_at + 归档去重)
        end
        Note over Loop,DB: 若进程中途崩溃，重启时 reconcile_orphaned_runs<br/>将遗留 running 标为 failed(process_interrupted)，<br/>用户可基于已落盘轮次调用 POST /continue 续跑！
    end
```

### 关键工程细节
1. **护盾检查点提交（`loop.py:_checkpoint`）**：每轮结算完消息（包括被取消后补齐 `outcome_unknown/not_started` 回执时），用 `asyncio.shield` 包裹 `on_checkpoint(checkpoint)` 等待当前短事务提交完毕，绝不把正在写库的事务半途拦腰取消。
2. **防重复落盘与归档去重**：`persist_progress` 校验持久化游标 `run.persisted_count <= session.message_count <= end`，仅增量写入本轮新增消息；诊断归档建有唯一索引 `uk_diag_run_tool_call (run_id, source_tool_call_id)` 防止同一归档被重复写入。
3. **启动孤儿对账与懒兜底（`reconcile_orphaned_runs`）**：FastAPI 启动 `lifespan` 时把上个崩溃进程遗留的 `status == "running"` Trace 批量标记为 `failed / process_interrupted`；若启动瞬间业务库暂不可用，不阻塞 `/health`，而是在接收首笔 run 前由 `registry.recover(sessions)` 懒执行对账。随后前端识别到历史末尾是合法边界（`user` 或 `tool_result`），展示「继续生成」调用 `POST /sessions/{id}/continue` 无缝续跑。
4. **跨请求幂等键（`Idempotency-Key`）**：
   - 数据库唯一约束 `uk_traces_user_session_idem (user_id, session_id, idempotency_key)`（MySQL 使用 `utf8mb4_bin` 区分大小写）；
   - 对请求操作与规范化 JSON 计算 SHA-256 `request_fingerprint`：键同且指纹异 → `409 IDEMPOTENCY_CONFLICT`；键同且仍在跑 → `409 SESSION_BUSY`（附带 `run_id`）；键同且已完结 → 复核当前访问权限后直接 SSE 重放终态消息与归档（`replayed=True`），零额外 LLM 费用。

---

## 4. Stage L：在线自校准三级 Token 预算压缩与历史检索

代码位置：[src/tuagent/context.py](../../src/tuagent/context.py)（`TokenBudgetCompactor`）与 [backend/app/services/history_tool.py](../../backend/app/services/history_tool.py)。

### 4.1 为什么“按字符截断”不够用？
旧版 `compact_tool_results` 仅按 80,000 字符粗算且漏算 `system_prompt` 和 10 个工具的 JSON Schema，面对中英文混排、密集 JSON 标点或不同厂商分词器时误差极大。

### 4.2 `TokenBudgetCompactor` 四大核心设计
1. **完整请求口径**：把 `system_prompt`、所有 `tools` 的 JSON Schema、每条消息协议开销（`+4`）、`ToolCall` 参数及 `ModelToolResult` 全部纳入预算。
2. **零依赖估算 + 在线 EMA 自校准（不引入 `tiktoken` 污染核心 SDK）**：
   - 估算器 `estimate_tokens` 按十分之一 Token 整数累加：非 ASCII 字符（汉字等）`1.3 tok/char`、ASCII 字母数字 `0.3`、JSON 标点与空白 `0.5`（也支持外部注入自定义 `token_counter`）；
   - **在线自校准（`calibrate`）**：每轮收到真实模型返回的 `ModelUsage.prompt_tokens` 后，计算观测系数 `observed = clamp(prompt_tokens / raw_estimate, 0.7, 1.8)`，平滑更新 `self.ratio = (self.ratio + observed) / 2`！无论切到 DeepSeek、Qwen 还是 OpenAI，几轮内自动贴合该模型真实分词倍率。
3. **三级压缩阶梯（`max_context_tokens=64000`, `reserve_output=4096`, `trigger=0.72`, `target=0.55`）**：
   - **永久保护名单（`_protected_results`）**：所有已加载的 `load_skill` 回执 + **最新一次成功的 `update_plan`** 永不被压缩；
   - **Level 1（结构化回执摘要 `_receipt_summary`）**：对最近 4 轮工具批次之前的旧回执，保留 JSON 核心元数据（`status/table_name/requested_range/counts/event_count/new_trigger_count`）及去重后的 `codes`、`pages`（各上限 32 个），剥离大段遥测数组与摘录正文；
   - **Level 2（前缀多轮折叠 `_fold_prefix`）**：若仍超 `target`，保留最近 2 个用户轮次，将更早前缀折成一条摘要 `UserMessage`（附强制提醒：`[历史轮次已压缩，如需引用已折叠回执中的具体数值或原文，请重新调用对应只读工具核实]`）；**最精巧的细节**：如果被折叠的前缀里藏着受保护的 `load_skill`/`update_plan` 回执，折叠器会自动为其重新生成配对的 `AssistantMessage(tool_calls=...)` 存根，严守消息配对不变量！
   - **Level 3（二分硬截断 `_clip_receipt`）**：若仍超 `hard_limit = floor(input_limit / ratio)`，对非保护回执用二分搜索精确截断到剩余 Token 额度；若连固定 Prompt + 保护项都超限，在发请求前直接抛 `ContextWindowExceeded` 止损。
4. **纯投影原则 + 跨会话历史检索（`search_diagnosis_history`）**：
   - 压缩**绝不改写原始 `agent.history`**，保障 `submit_diagnosis_record` 核验完整性；
   - 不做不可控的“自由聊天记忆提炼”，而是提供严格受 `user_id` 和 `allowed_sources` 双隔离的只读工具 `search_diagnosis_history`，让 Agent 按需查同设备已核验历史归档，并在回执显式标注“仅作历史参考，当前结论须以本次遥测取证为准”。

---

## 5. Stage M + v5.3：弹性退避、背压 SSE 队列与配额限流闭环

1. **流式安全退避装饰器（[resilient.py](../../src/tuagent/providers/resilient.py) `ResilientModelProvider`）**：
   - 仅对可恢复错误（HTTP `429/500/502/503/504`、`TimeoutError`/`APITimeoutError`/`ConnectTimeout`/`ReadTimeout`）重试；`400/401` 快速失败；
   - **Pre-Emission 重放安全铁律**：追踪 `emitted` 标记——**一旦已经向客户端吐出任意一个 `ModelTextDelta`，中途断流绝不重试**（避免流式正文重复输出），直接返回 EOF 让 `_RunLoop` 标为 `model_stream_incomplete` 供安全续跑；
   - **Full-Jitter 指数退避 + `Retry-After`**：等待 `max(_retry_after(exc), random.uniform(0, ceiling))`（同时解析数字秒和 RFC 7231 HTTP 日期头），`await asyncio.sleep` 原生响应取消与 run 截止时间；重试耗尽后自动切换 `fallback_provider` 并在 `ModelReply` 上打上实际 `model_name` 供 Trace 和计费使用。
2. **优先级有界背压 SSE 队列（[run_events.py](../../backend/app/services/run_events.py) `EventQueue`）**：
   - 旧版无界队列在前端网络卡顿时会撑爆服务端内存；新版默认有界 `sse_queue_maxsize = 512`；
   - 队列满时按事件优先级丢弃：**`run_start (3) > tool_end / plan_update (2) > 其他控制事件 (1) > text_delta (0)`**，优先牺牲可从最终历史恢复的文本分片，死保状态控制帧有序不丢；终态帧（`diagnosis_record / error / run_end`）通过惰性生成器排出，生产者永不因慢消费者阻塞死锁。
3. **单飞锁、滑动窗口限流与统一配额闭环（`rate_limit.py`、`quota_service.py`）**：
   - **并发与速率**：`MemoryRateLimiter` 在事件循环内原子校验全局最大并发（默认 20）、每用户最大并发（默认 2）与 60 秒滑动窗口 RPM（默认 10，返回精确 `Retry-After`）；若建任务失败则退还 RPM 额度；
   - **v5.3 统一配额零值语义**：`user_quotas` 中 `NULL` 表示继承系统默认（日 50 万 Token），`0` 统一表示“不限额”（修复了早期 Token=0 禁止运行而 Cost=0 不限额的语义割裂），`> 0` 按 UTC 自然日实时统计并拦截（`429 QUOTA_EXCEEDED`）；
   - **并发局部修改与反 N+1 优化**：管理员修改配额使用方言级原子 UPSERT（MySQL `ON DUPLICATE KEY UPDATE` / SQLite `ON CONFLICT DO UPDATE`），仅更新 `exclude_unset=True` 字段；管理端列表页用 **2 次批量查询**（当页用户配额 + `GROUP BY user_id` 当日用量聚合）彻底消除 N+1。

---

## 6. Stage N：零内容 Trace、脱敏 Flight Recorder 与可观测性

1. **零内容 `TraceRecorder`（[trace.py](../../src/tuagent/trace.py)）**：事件驱动记录 `run → turn → tool` 单调时钟跨度、精确 `ttft_ms`（从 `provider.stream()` 到首字，不含压缩耗时）、`model_duration_ms`、`stream_chunks` 和并行工具真实重叠区间，不存敏感正文，通过 `compose_event_handlers` 隔离观察者异常。
2. **脱敏 gzip Flight Recorder（[flight_recorder.py](../../backend/app/services/flight_recorder.py)、[redaction.py](../../src/tuagent/redaction.py)）**：
   - 生产排障经常需要看“那一轮到底给模型发了什么”，但直接全存进 MySQL 会迅速撑爆 `run_traces` 且有密钥泄漏风险；
   - 设计按需开关的 `on_model_exchange` 钩子，经 `redact_value` 递归脱敏结构化字段（`password/token/secret/api_key/database_url` 等）与自由文本（`Bearer`、`sk-*`、`eyJ*` JWT、数据库 URI）后，压缩为 `storage/traces/{user_uuid}/{run_uuid}.jsonl.gz`（`O_NOFOLLOW` + `0o600` 权限 + 7 天定时清理）；
   - 回放接口 `GET /api/v1/runs/{run_id}/replay` 严格受 RBAC 和设备范围撤销校验保护，且响应头 `Cache-Control: no-store`。
3. **Prometheus `/api/v1/metrics` 与 W3C 追踪（[metrics.py](../../backend/app/services/metrics.py)、[logging.py](../../backend/app/core/logging.py)）**：
   - 支持独立 `METRICS_TOKEN`（常量时间 `hmac.compare_digest`）或管理员 JWT 双鉴权；
   - 暴露 `tuagent_active_runs`、`tuagent_runs`、`tuagent_tokens`、`tuagent_estimated_cost_usd`、`tuagent_llm_ttft_seconds`、`tuagent_tool_duration_seconds` 及 `TimedTelemetrySource` 拆分计时（把 `telemetry_db_connect_seconds` 和 `telemetry_query_seconds` 分开，精准定位过 5.3s 连接长尾！）；
   - **防指标基数爆炸**：未知模型归入 `"other"`、未知工具归入 `"unknown"`；全局 `RequestContextMiddleware` 透传 `X-Request-Id` 与 W3C `traceparent`。

---

## 7. 面试高频追问 Q&A

### Q1：你的 Token 压缩既不依赖 `tiktoken`，怎么保证估算准？压缩时把旧的 `AssistantMessage` 折掉了不会破坏工具调用配对吗？
**回答模板**：估算准靠两步：首先内置 CJK/ASCII/JSON 差异化权重（汉字 1.3、字母数字 0.3、标点 0.5）给出合理初值；更重要的是**在线 EMA 自校准**——每轮拿到模型响应里的真实 `prompt_tokens` 后，拿 `prompt_tokens / raw_estimate`（钳位在 `0.7~1.8`）更新平滑倍率 `ratio`，所以不管换哪家模型，一两轮就贴合真实分词器。至于消息配对：`_fold_prefix` 折叠旧用户轮次时，会检查被折叠区域里有没有受保护的 `load_skill` 或最新 `update_plan` 回执，如果有，就只提取对应这几个被保留回执的 `ToolCall` 构造成精简 `AssistantMessage(tool_calls=...)` 存根插在回执前面，彻底避免孤儿 `ToolResultMessage` 导致模型报 400。

### Q2：模型流式调用重试时，如何防止前端看到两遍重复的字？
**回答模板**：在 `ResilientModelProvider.stream` 里维护了 `emitted` 和 `terminal` 两个状态位。只有在**还没吐出任何 `ModelTextDelta` 之前**（例如建连超时、首包前返回 429/502/503）才会走 Full-Jitter 退避重试或切备用模型；一旦 `emitted=True` 后半路断流，绝对禁止重试，直接正常结束生成器让上层 `_RunLoop` 感知到缺少终态 `ModelReply`，标成 `model_stream_incomplete`，用户可按需点「继续」续跑。

### Q3：如果你们以后要部署多个 Uvicorn Worker（横向扩容），当前架构哪里会出问题，怎么改？
**回答模板**：非常清楚当前的单 Worker 边界——目前 `ActiveRunRegistry`（会话互斥锁与取消句柄）、`MemoryRateLimiter`（并发与滑动窗口 RPM）、`ManualJobRunner`（手册建库任务锁）和 `WakeRegistry`（语音 WS 票据与单连接挤占）都在单进程内存里。如果直接开多 Worker，同一会话发到不同进程会绕过互斥锁。扩容路线我们在 ADR-011 Stage O 已经设计好了：把 `SessionLockBackend` 和限流器抽象切到 Redis（带租约 TTL + Lua 原子脚本），把 `ManualJobQueue` 切到 MySQL 8 `SELECT ... FOR UPDATE SKIP LOCKED` 持久化租约队列，跨进程 `abort` 通过 Redis Pub/Sub 广播给持有运行任务的 Worker。

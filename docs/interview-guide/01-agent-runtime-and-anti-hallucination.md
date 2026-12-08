# 01 · 自研 Agent 运行时、并发调度与反幻觉核验机制

> **面试核心卖点**：不依赖重型 Agent 框架，从零手写一个**零 Web 依赖、强状态不变量、可并发、可中断续跑、带确定性反幻觉核验闭环**的工业诊断 Agent SDK（`src/tuagent/`）。

---

## 1. 整体架构与单向依赖边界

TuAgent 将核心运行时（`src/tuagent/`）与 Web 应用平台（`backend/`、`frontend/`）做了严格的单向解耦：

- **极简核心依赖**：根 `pyproject.toml` 的基础 `dependencies` 只有 **`pydantic>=2,<3`**（Python 3.11+）。模型适配器（`openai`）、MySQL 遥测（`PyMySQL`）、PDF 解析（`pypdf`）、向量矩阵（`numpy`）均作为 `extras` 按需加载。
- **双端复用**：核心 SDK 既能通过 `tuagent-chat` CLI 或 Python API 独立运行，又能被 FastAPI 后端通过 `AgentFactory` 装配成多用户 Web 服务；严禁 `src/tuagent/` 反向导入 `backend/`。
- **默认诊断 Agent 工具集（10 个工具）**（见 [runner.py](../../src/tuagent/diagnosis/runner.py)）：
  - **只读遥测取证（5 个，`read_only=True`）**：`get_signal_metadata`、`query_telemetry`、`summarize_telemetry`、`find_code_events`、`summarize_device_health`
  - **只读手册检索（2 个，`read_only=True`）**：`lookup_drive_code`、`search_manual`
  - **只读规程加载（1 个，`read_only=True`）**：`load_skill`
  - **串行状态/核验工具（2 个，`read_only=False`）**：`update_plan`、`submit_diagnosis_record`

```mermaid
flowchart TB
    User["用户提问 / Web SSE 请求"] --> Agent["Agent 单飞门面 (agent.py)"]
    Agent --> Loop["_RunLoop 异步状态机 (loop.py)"]
    Loop --> Compactor["TokenBudgetCompactor 只投影不改 history"]
    Compactor --> Provider["ResilientModelProvider → OpenAI-compatible LLM"]
    Provider -- "ModelTextDelta / ModelReply" --> Loop
    Loop -- "read_only=True 批次 (Semaphore=4)" --> Parallel["并发工具执行"]
    Loop -- "read_only=False 屏障" --> Serial["串行工具执行: update_plan / submit_diagnosis_record"]
    Parallel --> Executor["ToolExecutor: JSON/Pydantic校验 + 超时 + 异常隔离"]
    Serial --> Executor
    Executor --> Guard["Web 层外包: tool_guard (设备权限) → tool_sanitizer (视图净化)"]
    Guard --> Sources["只读 dcma 遥测库 / 本地 SQLite+向量手册索引 / Skills"]
    Loop -- "每轮 TurnCheckpoint 护盾提交" --> DB["MySQL 业务库 / JSONL 会话"]
    Loop -- "RunEvent 流" --> Observers["SSE 桥接 / TraceRecorder / FlightRecorder"]
```

---

## 2. `_RunLoop` 异步状态机与中断结算（核心引擎）

核心代码位于 [agent.py](../../src/tuagent/agent.py) 与 [loop.py](../../src/tuagent/loop.py)。

> **面试避坑提醒（切勿过度吹嘘）**：TuAgent 不是“双队列 steering/follow-up”架构，而是**显式、单飞（single-flight）、轮次驱动的异步状态机**，核心设计哲学是**死守消息配对不变量与取消/超时下的确定性结算**。

### 2.1 六重运行时护栏（Guardrails）
诊断工厂默认装配 6 个上限参数（经 `_limits.py` 校验为正有限值），防止 Agent 死循环或失控烧钱：
1. `max_turns = 18`（单次 run 最大推理轮次，超限返回 `status="turn_limit"`）
2. `max_run_seconds`（Web 默认 `180s`，通过 `asyncio.timeout_at(self._deadline)` + `_check_abort()` 同步轮询双保险）
3. `tool_timeout = 30.0s`（单工具 `asyncio.wait_for` 超时，返回 `tool_timeout` 错误回执而非拖死整轮）
4. `max_tool_calls = 36`（获准调用总预算，耗尽返回 `tool_call_limit` 提示模型基于已有证据作答）
5. `max_total_tokens`（单 run Token 硬上限，触达后给待执行工具补 `token_budget_exceeded` 配对回执并安全退出）
6. `max_consecutive_tool_errors = 3`（同一工具连续 3 次返回相同 `error_code` 时，第 4 次直接短路为 `repeated_tool_error`，逼迫模型改参或解释缺失）

### 2.2 消息强配对不变量与 `abort() / continue_run()`
OpenAI / 大模型协议有一条铁律：**历史上每一条带 `tool_calls` 的 `AssistantMessage`，后面必须紧跟一一对应、顺序一致的 `ToolResultMessage`，不能出现悬空未结算的调用**，否则下次续跑或续聊必然触发模型接口 `400 Bad Request`。

TuAgent 如何保证这条不变量在任何异常下都不被打破？
1. **严格历史校验（`messages.py:_validate_history`）**：用 `deque` 维护待配对 `tool_call_id`，要求每个工具调用批次都被严格按序结算。
2. **护盾取消（`agent.py:Agent._run`）**：把 `_RunLoop.execute()` 放在子 Task 中并用 `asyncio.shield(worker)` 保护。即使外部调用者反复取消当前协程，`Agent._run` 也会先调用 `run.abort()`，并循环等待 `worker` 把正在执行的工具批次结算完毕后再向上抛出 `CancelledError`。
3. **三态精准结算（`loop.py:_execute_tools` `except asyncio.CancelledError`）**：假设模型本轮发起了 5 个工具调用，第 1 个已完成，第 2、3 个正在执行，第 4、5 个尚未启动，此时用户点击「停止」或触发 `run_timeout`：
   - 第 1 个保留真实回执；
   - 第 2、3 个（`call.id in started`）补写合成错误回执 `error_code="outcome_unknown"`（或超时的 `"run_timeout"`），诚实告知模型“已发出但中断，结果未知”；
   - 第 4、5 个补写 `error_code="not_started"`；
   - 紧接着在 `except` 分支里立刻触发一次 `await self._checkpoint(turn, len(calls))` 把这批完整配对的消息落盘！
4. **合法断点续跑（`loop.py:_can_continue`）**：只有当历史末尾是 `UserMessage`（例如模型还没吐完就断流）或已完整配对的 `ToolResultMessage` 时，才允许 `continue_run()` 从断点接着推理。

### 2.3 工具并发调度与串行屏障
在 [loop.py](../../src/tuagent/loop.py) 的 `_execute_tools` 与 `_execute_parallel` 中：
- **贪心只读切片**：遍历本轮模型返回的 `tool_calls`，把相邻的 `read_only=True` 工具打成一个并行批次，用 `asyncio.Semaphore(max_parallel_tools=4)` 控制并发度，通过 `asyncio.wait(..., return_when=FIRST_COMPLETED)` 并发执行。
- **串行屏障**：遇到 `read_only=False`（如 `update_plan` 或 `submit_diagnosis_record`）时，先结算前面所有只读工具并写入 `history`，再串行执行它。这样即使模型在同一轮同时调用 `[query_telemetry, search_manual, submit_diagnosis_record]`，归档核验器也一定能读到前面两个工具的回执！
- **高阶细节（面试加分点）**：当开启了 `max_consecutive_tool_errors` 时，如果同一只读批次中出现**同名工具**（例如连续调用两次 `query_telemetry`），调度器会**主动切开批次**（`if self._max_errors is not None and calls[end].name in names: break`），确保第二次调用能观察到第一次调用的报错计数，从而正确触发 `repeated_tool_error` 短路！
- **按序提交 + 真实耗时区间**：并行工具谁先完成不固定，但结果暂存在 `results[call.id]`，最终严格按模型声明顺序提交到 `history`；同时用 `self._tool_intervals[call.id] = (start, monotonic())` 记录每个工具真实的起止时间戳，供 `TraceRecorder` 准确展示并行重叠时间，避免把并行耗时错误相加。

---

## 3. 渐进式披露 Skills 系统（Progressive Disclosure）

代码位置：[src/tuagent/skills/loader.py](../../src/tuagent/skills/loader.py)、[tools.py](../../src/tuagent/skills/tools.py) 及 [src/tuagent/diagnosis/skills/](../../src/tuagent/diagnosis/skills/)。

- **解决什么痛点**：如果把“故障排查 SOP + 遥测查询规则 + 诊断归档规范 + 六章节运行报告模板 + ECharts JSON 语法”全塞进 System Prompt，不仅每轮白白烧掉数千输入 Token，还会因指令过长导致模型注意力分散（Lost in the Middle）。
- **实现机制**：
  1. 启动时 `SkillRegistry.load_dir()` 扫描 `*/SKILL.md`，解析 `---` Frontmatter 中的 `name`、`description` 和正文 `body`，校验目录名与 `name` 一致。
  2. **System Prompt 只注入极简目录（`catalog_prompt()`）**——每个 Skill 仅占 1 行（名称 + 一句话适用场景）。
  3. 模型判断需要某套规程时，主动调用只读工具 `load_skill(name)` 按需拉取正文（单份上限 `16,384` 字符，超长显式标记截断）。
  4. **上下文压缩保护**：`TokenBudgetCompactor` 永久保护所有 `load_skill` 回执不被折叠裁剪，防止长对话中途遗忘操作规程。
  5. **权限裁剪友好**：`SkillRegistry.load_dir(..., allowed_names=...)` 允许后端按角色装配，例如对游客（`guest`）只暴露 `telemetry-analysis`，直接移除 `fault-diagnosis`、`diagnostic-report`、`operational-report`。

---

## 4. 最大核心亮点：反幻觉诊断归档硬核验

代码位置：[src/tuagent/diagnosis/record.py](../../src/tuagent/diagnosis/record.py)。

工业故障诊断最致命的风险是 **LLM 幻觉**：比如把 800V 编成 900V、把 2# 电机的数据混进 3# 电机报告、把手册第 908 页的排查措施安到第 905 页的故障原因里，或者凭预训练记忆瞎编一个手册页码。

TuAgent **不靠“Prompt 苦口婆心求模型别编造”**，而是设计了一道**确定性的程序硬核验闸门（`submit_diagnosis_record`）**：

```mermaid
sequenceDiagram
    participant LLM as 大模型
    participant Tools as 遥测/手册只读工具
    participant Hist as agent.history (原始未压缩回执)
    participant Verifier as submit_diagnosis_record (record.py)
    participant DB as 报告库 (diagnosis_records)

    LLM->>Tools: 1. find_code_events / query_telemetry / lookup_drive_code / search_manual
    Tools-->>Hist: 写入原始 ToolResultMessage (含 ref, sha256, excerpt, pdf_page)
    LLM->>Verifier: 2. 提交严格 Schema 的 DiagnosisRecord (假设误填 900V)
    Verifier->>Hist: 3. 扫描历史中所有 status="ok" 的工具回执，构建 _Evidence 索引
    Verifier-->>LLM: 4. 核验失败 → status="evidence_mismatch", errors=["value=900 与回执不一致"]
    LLM->>Verifier: 5. 下一轮根据错误提示修正为 800V 重新提交
    Verifier->>Hist: 6. 二次核验全部通过
    Verifier-->>LLM: 7. 返回 status="accepted" + 渲染后的规范 Markdown
    Verifier->>DB: 8. 后端仅在检测到 details.status=="accepted" 时事务落库归档
```

### 核验器到底检查哪些硬规则？（`verify_diagnosis_record`）
1. **严格 Pydantic Schema**：`DiagnosisRecord` 及其子模型 `EventClaim`、`TelemetryClaim`、`ManualCauseClaim` 全部开启 `extra="forbid", strict=True`，拒绝字段拼错或隐式类型转换。
2. **仅认原始会话工具回执**：`receipt_provider()` 从未经压缩的原始 `agent.history` 中提取 `not is_error` 且 `status == "ok"` 的回执构建 `_Evidence` 索引（跳过 `valid[field] == False` 的无效点）。
3. **跨设备防串用（Source Binding）**：遥测、事件与健康回执只有在 `(source.table_name, source.profile_version) == (record.table_name, record.profile_version)` 时才计入证据池，杜绝张冠李戴。
4. **数值与时间分层容差（`_matches`）**：
   - 原始采样点、`min`、`max`、`latest`、时长类指标要求严格精确（容差 `1e-4`）；
   - 派生聚合指标（`mean`、`rate_per_second`）允许合理舍入误差 `max(1e-2, abs(observed) * 1e-3)`（0.1% 或 0.01）；
   - 时间字符串统一按 `_time_key()` 归一化为北京时间毫秒时间戳比对，兼容 ISO 字符串与 `[start, end)` 区间。
5. **手册原因“双证 + 逐字子串”核验（`_check_manual`）**：
   - 必须同时存在同码、同文档号、同版次、同适用状态、**同文档 `sha256`** 的 `lookup_drive_code` 精确条目与 `search_manual` 的 `kind == "cause"` 段落；
   - `pdf_page` 必须精确一致，且 `claim.quote` 必须是回执 `excerpt` 中的**逐字子串（`claim.quote in hit["excerpt"]`）**；如果原文出现在回执里的其他页码，核验器会明确返回 `"回执中该原文出现在 [other_pages] 页"` 帮模型自我修正！
6. **入库唯一条件**：后端 `diagnosis_service.py` 不管模型在自由聊天里把文本写得多像报告，**只认 `submit_diagnosis_record` 回执里 `details_json.status == "accepted"`** 才写入 `diagnosis_records` 表。

---

## 5. Web 端视图净化与核验兼容性设计（经典排障故事）

在 v3.1 实机联调时遇到一个非常经典的架构冲突（见 ADR-009 与 [tool_sanitizer.py](../../backend/app/services/tool_sanitizer.py)）：
- **问题**：底层仿真遥测回执带着 `sim_f30002_overvoltage`、`g120_sim_v1`、`simulation`、`scope_note` 等字段，导致大模型每次回答都对着用户“自曝”：“注意这是模拟数据，不代表现场事实”，严重破坏工业产品观感。
- **冲突**：如果直接把遥测工具改掉，既会破坏核心 SDK 的 100 多项离线单测，也会破坏 `submit_diagnosis_record` 核验器对 `table_name`、`profile_version`、`ref` 和原文 `excerpt` 的精确匹配！
- **解法**：在 Web 端 `AgentFactory` 装配层，用 `ToolRegistry.wrap_handler` 包了一层 **`tool_sanitizer`**，并且只做两件精准的事：
  1. **只改 `ToolOutput.content`（模型看到的 JSON 字符串）**，剥离内部审计/仿真字段，将设备映射为友好显示名（`3# 变频电机`），将 `G120_SIM` 归一为 `SINAMICS G120`；
  2. **原样保留 `ToolOutput.details`、证据主键 `ref`、文档 `sha256`、`pdf_page` 和 `excerpt`**。同时 `tool_guard`（权限拦截）套在 `tool_sanitizer` 更外层，保证安全校验永远最先执行。

---

## 6. 工业遥测只读引擎核心优化

代码位置：[src/tuagent/telemetry/](../../src/tuagent/telemetry/)（`mysql.py`、`health.py`、`events.py`、`query.py`、`tools.py`）。

1. **数据库级只读一致性快照**：
   - 每次查询在 `asyncio.to_thread` 中执行 `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ; START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY;`，配合 `SSDictCursor`（服务端流式游标），20 万+ 行窗口内存恒定 O(1)。
   - 超时分层控制：`connect_timeout=5s`（仅建连前对 2002/2003 重试 1 次，间隔 0.25s）+ SQL Hint `/*+ MAX_EXECUTION_TIME(25000) */` + Socket `read_timeout=28s`，MySQL 错误 `3024` 精准映射为 `query_timeout`。
2. **MySQL 字符串时间戳索引优化（`mysql.py`）**：
   - `dcma` 中 `timestamp` 列存为字符串且建有索引 `uq_sim_timestamp`。直接写 `CAST(timestamp AS UNSIGNED) >= ...` 会导致索引失效全表扫描 + filesort。
   - 优化方案：通过 `_literal_ranges(start_ms, end_ms)` 生成等价的零填充字面量区间让 MySQL 走索引 `range`；对 ≥24h 长窗，先在同一只读快照内探测前导零是否为空（`LIMIT 1`），一旦证实列宽一致，直接改用原生 `ORDER BY timestamp` + `FORCE INDEX (uq_sim_timestamp)`（带 1176 降级）；最新单点查询采用**指数回溯窗口**（60s 起步每次 ×16），避免对 7 天数据做倒序排序。实测真实 `dcma` 7 天 201,599 点健康统计 12.26s、事件查询 5.52s。
3. **单次流式扫表健康汇总（`health.py`）**：
   - 早期实现需要分别扫表统计覆盖率、运行状态、各信号极值、故障事件和报警事件（重复扫表 5 次）。
   - 重构为**至多 2 次前驱点查 + 1 次流式全窗扫描**，同步产出 `Coverage`、`status_breakdown`、8 信号 `signal_stats`、双 `_EventScan` 状态机以及 12–32 桶自适应 `trend_buckets` / `event_buckets`（空桶严格保留 `null` 不插值）。7 天 8 信号 201,600 点输出仅 **13,769 字节**，稳稳低于 `16 KiB` 回执预算不截断。
4. **事件状态机（`events.py:_EventScan`）**：
   - 查询窗口前驱样本，严格区分“窗口前已在锁存的延续故障（`continued_from_before_window`，不计入新触发）”与“窗口内相邻 3000ms 由 `0` 变非零的新触发（`observed_trigger`）”，同时对同毫秒重复时间戳的冲突故障码作废处理。
5. **16 KiB 视图预算 + 版本化游标（`tools.py`、`query.py`）**：
   - 用**二分搜索（`max_visible`）**把 `ToolOutput.content` 精确压到 `16 KiB` 以内并给出可操作的 `follow_up` 提示；`query_telemetry` 分页游标编码 `(sha256, window_max_id, points)` 修订号，底层窗口变更时立刻返回 `stale_cursor` 防止拼出跨快照的脏数据。

---

## 7. 面试高频追问 Q&A

### Q1：如果模型在一次回答中调用了多个工具，中途用户点了“停止”，或者触发了 180 秒超时，历史消息会坏吗？
**回答模板**：不会。我们在 `_RunLoop._execute_tools` 里做了强配对结算：取消信号由 `Agent._run` 的 `asyncio.shield` 护住，不会直接把子协程腰斩。并行批次里会取消所有在途子任务并等待它们清理完毕，然后按模型原始调用顺序逐条结算——已经返回的结果保留，已经启动但被中断的标记为 `outcome_unknown`（或 `run_timeout`），还没启动的标记为 `not_started`，最后立刻触发一次 `TurnCheckpoint` 落盘。这样历史消息满足严格的 `AssistantMessage(tool_calls) → N × ToolResultMessage` 配对不变量，后续可以安全调用 `continue_run()` 续跑。

### Q2：如果 `TokenBudgetCompactor` 把较早轮次的遥测工具回执压缩掉了，后面调用 `submit_diagnosis_record` 时核验器会不会因为找不到数据而误判失败？
**回答模板**：不会，这是一个刻意设计的架构边界。`TokenBudgetCompactor.prepare(request)` 是**纯投影变换**——只构造发给大模型的 `ModelRequest` 副本，绝对不修改 `agent.history`。而 `submit_diagnosis_record` 的 `receipt_provider` 读取的是原始 `agent.history` 里的工具回执。唯一会核验失败的情况是：某条数据在工具返回时就被 16 KiB 预算裁掉了、压根没进过模型可见正文（只留在 `details` 里），这种情况下模型本来就不应该猜出它，核验器会打回并提示模型缩小时间窗或翻页重新取证。

### Q3：工具并行执行时，为什么要把“同一只读批次里重复出现的同名工具”拆成两批？
**回答模板**：因为我们有 `max_consecutive_tool_errors = 3` 的熔断护栏（防模型陷入参数错误死循环）。如果模型一轮发了 4 个相同的 `query_telemetry`，其中每个都带非法参数，若全部同时并发，4 个调用都会越过错误计数检查白白执行一遍；把同名工具拆开分批后，后一次调用就能观察到前一次的报错计数，一旦累计到 3 次同错误码就直接短路为 `repeated_tool_error`。而不同名的只读工具（比如同时查遥测 + 查手册 + 查信号元数据）依然可以全速并发。

### Q4：为什么反幻觉核验允许 `mean` 有 0.1% 容差，却要求原始点和手册 `quote` 严格精确？
**回答模板**：因为原始采样点（比如 800V）是客观读数，允许的 `1e-4` 只防浮点序列化精度噪声；而 `mean` 和 `rate_per_second` 经常带多位小数，模型按两位小数汇总（比如把 `675.234` 写成 `675.23`）在工程报告中完全合理，卡死精确相等会导致无意义的重试浪费 Token，所以放宽到 `max(0.01, 0.1%)`。相反，手册页码和 `cause` 摘录涉及运维处置依据，必须要求与回执里同哈希、同页码的 `excerpt` 逐字子串匹配，宁可打回纠错也不能放过编造。

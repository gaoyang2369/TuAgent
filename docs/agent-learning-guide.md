# TuAgent · Agent 与 Harness 源码实战学习指南

想从一次 Web 诊断读懂工具调用、上下文、规划、评估、监控与部署，可以配合阅读[《TuAgent 如何把一次模型调用做成可用的诊断产品》](architecture/2026-12-02-001-agent-harness-walkthrough.md)。其中用 800 V 证据核验和手册冻结盲测串起源码、实验与实现边界。

这份指南不是“功能说明书”，而是一份**带你真正吃透 Agent 运行时与 Harness 工程的源码学习路线**。

很多人在用 AI 辅助写项目时会遇到同一个困惑：**代码跑通了、测试全绿了，但自己并没有真正学会**。解决这个问题的关键不是把 30 个文件从头背到尾，而是按**“核心循环 → 并发与取消 → Skills 与上下文 → 证据核验 → Harness 护栏”**的顺序，**带着设计问题读关键代码，再通过动手拆修和小实验把设计直觉刻进脑子里**。

---

## 学习路线总览（6 个模块）

| 模块 | 主题 | 必读源码（精简核心，不到 1000 行） | 学完要掌握的核心工程直觉 |
|---|---|---|---|
| **模块 1** | 最小 Agent 循环（Pi Agent 核心） | `messages.py`、`model.py`、`agent.py`、`loop.py`（前半） | Agent 循环本质是什么？消息历史为什么必须有配对不变量？ |
| **模块 2** | 工具抽象、并发调度与取消语义 | `tools/registry.py`、`tools/executor.py`、`loop.py`（`_execute_tools`） | 为什么只读能并发、写操作必须串行？取消时怎样不把会话搞脏？ |
| **模块 3** | Skills 渐进式加载与上下文压缩 | `skills/loader.py`、`skills/tools.py`、`context.py` | 为什么不要把所有 prompt 塞进 system prompt？压缩阈值设错会发生什么真实事故？ |
| **模块 4** | 领域工具设计 & RAG 工程 | `telemetry/events.py`、`telemetry/health.py`、`manual/vectors.py` | 好工具与差工具的区别是什么？为什么 RAG 必须区分精确查码与语义检索？ |
| **模块 5** | 反幻觉闭环：结构化证据核验 | `diagnosis/record.py`、`diagnosis/runner.py` | 如何用“提交 → 程序硬核验 → 报错自修”替代脆弱的文本正则？ |
| **模块 6** | Agent Harness 工程全景 | `trace.py`、`session.py`、`loop.py`（护栏）、`cli.py` | 上线真实大模型前，为什么必须补超时、预算、防死循环、熔断与 Trace？ |

---

## 模块 1：最小 Agent 循环（Pi Agent 核心）

### 为什么先学这个？
几乎所有 Agent 框架（Pi Agent、Claude Code、Codex、OpenAI Agents）剥掉包装后，核心都是同一个 `while` 循环：**构造请求 → 调用模型 → 有工具调用就执行并追加结果 → 再调用模型，直到无工具调用或达到上限**。

### 必读文件与关键行
1. 先读测试：[tests/test_loop.py](../tests/test_loop.py)（看一个最小工具往返在外部长什么样）。
2. 再读数据结构：[src/tuagent/messages.py](../src/tuagent/messages.py) 与 [src/tuagent/model.py](../src/tuagent/model.py)。
3. 再读状态机：[src/tuagent/agent.py](../src/tuagent/agent.py) 与 [src/tuagent/loop.py](../src/tuagent/loop.py) 的 `_advance()`、`_run_turn()`、`_read_reply()`。

### 读代码时重点看这 4 个设计决策
- **运行、轮次、工具调用三层边界**：一次 `agent.run()` 是一个 `run`，每次请求模型是一个 `turn`，一个 `turn` 里模型可以提出 0 个或多个 `ToolCall`。
- **内部历史 vs 模型投影（`_project_message`）**：`ToolResultMessage` 带着本地 `details`（比如完整未截断的数据）和 `error_code`，但发给模型前会被投影成精简的 `ModelToolResult(tool_call_id, content, is_error)`——**应用层数据绝不意外泄漏给 LLM**。
- **消息配对不变量（`_validate_history`）**：LLM API（OpenAI/Anthropic/DeepSeek）严格要求每一条 `AssistantMessage(tool_calls=[c1, c2])` 后面必须紧跟 `c1`、`c2` 的 `ToolResultMessage`，不能少、不能乱序、不能插入其他消息。TuAgent 把这个约束写成了可随时校验的不变量。
- **流式协议隔离（`providers/chat_completions.py`）**：核心循环只依赖 `ModelProvider` 协议（`stream() -> AsyncIterator[ModelEvent]`），因此 125 项核心测试可以完全用 `ScriptedModel` 离线秒跑，不需要联网烧 API。

### 自测问题
1. 为什么循环要等流结束、收到完整的 `ModelReply` 并校验完所有 `ToolCall` ID 后，才把 `AssistantMessage` 写入历史？
2. 如果模型回复以 `stop_reason="length"`（输出被截断）结束，且末尾带着半截 JSON 工具调用，循环怎么处理？为什么不能执行它？

### 动手实验 1（强烈建议自己做）
- 在 `tests/` 下新建一个临时脚本，用 `ScriptedModel` 和 `Agent` 手写一个只有 20 行的自定义工具（例如 `calculate_power(torque, speed)`），不看 `diagnosis/`，自己走通一遍 `run()` → 工具调用 → 观察 `agent.history` 里 4 条消息的精确结构。

---

## 模块 2：工具抽象、并发调度与取消语义

### 必读文件
- [src/tuagent/tools/registry.py](../src/tuagent/tools/registry.py)（工具注册、JSON Schema 生成、快照冻结）
- [src/tuagent/tools/executor.py](../src/tuagent/tools/executor.py)（参数校验、超时包装、错误归一化）
- [src/tuagent/loop.py](../src/tuagent/loop.py) 中的 `_execute_tools()` 和 `_execute_parallel()`
- [tests/test_lifecycle.py](../tests/test_lifecycle.py) 与 [tests/test_parallel_tools.py](../tests/test_parallel_tools.py)

### 读代码时重点看这 4 个设计决策
1. **为什么用 Pydantic 定义工具入参**：一份 `BaseModel` 同时干两件事——注册时自动生成发给模型的 JSON Schema（`model_json_schema()`），执行时做运行时校验（`model_validate_json()`），出错时把字段级错误文本直接返给模型让它下一轮自修。
2. **工具错误为什么不抛异常终止循环**：`ToolExecutor.execute()` 把未知工具、坏 JSON、参数校验失败、超时、handler 异常全部归一化为 `ToolResultMessage(is_error=True, error_code=...)`。**在 Agent 里，工具报错是给模型的反馈信号，不是程序崩溃**。
3. **只读并发 + 串行屏障**：在 `_execute_tools()` 中，连续的 `read_only=True` 工具会组成一个并发批次（受 `asyncio.Semaphore(max_parallel_tools)` 限流），但写回历史时**严格按模型声明顺序提交**；遇到非只读工具（如 `submit_diagnosis_record`）立即作为屏障串行执行，保证它能看到同批前面的只读结果。
4. **取消时的 `asyncio.shield` 结算**：读 `agent.py` 第 90~102 行和 `loop.py` 第 376~434 行。当用户在工具执行一半时按 `Ctrl+C` 或调用 `abort()`，直接让任务炸掉会留下“半截未配对的历史”，导致整个会话报废。TuAgent 用 `shield` 保证收尾完成：已跑完的保留结果、跑一半的记 `outcome_unknown`、没开始的记 `not_started`，之后用户依然可以 `continue_run()` 或继续发新消息。

### 动手实验 2
- 看完 `tests/test_parallel_tools.py` 后，试着故意把 `loop.py` 里按声明顺序提交的 `for call in calls[settled:end]:` 改成按完成顺序提交，跑一遍测试看看哪条断言会失败，体会为什么顺序不变量这么重要。

---

## 模块 3：Skills 渐进式加载与上下文压缩

### 必读文件
- [src/tuagent/skills/loader.py](../src/tuagent/skills/loader.py) 与 [src/tuagent/skills/tools.py](../src/tuagent/skills/tools.py)
- [src/tuagent/diagnosis/skills/](../src/tuagent/diagnosis/skills/) 下的 4 份 `SKILL.md`
- [src/tuagent/context.py](../src/tuagent/context.py)

### 为什么需要 Skills（渐进式披露 / Progressive Disclosure）？
如果把数据查询、三种故障诊断、运行报告模板全部硬塞进 `system_prompt`：
- 简单问一句“F30002 是什么意思”也要每轮白烧几千 token；
- 规程一多，彼此的约束会互相冲突、稀释模型注意力。

Pi Agent 的解法是：**常驻目录 + 按需加载**。`SkillRegistry.catalog_prompt()` 只把每个 Skill 的 `name` + `description`（几十个字）放进 `system_prompt`，正文留在 `SKILL.md` 里；模型判断任务匹配后再调用 `load_skill(name)` 把规程读进当前会话。

### 真实事故复盘：上下文压缩的“800 V 丢失案”
这个项目在接真实 DeepSeek 跑端到端验收时，踩过一个非常经典的 Agent 工程坑，值得你重点体会：
1. **当时配置**：`compact_tool_results(keep_recent_turns=2, max_chars=2000)`。
2. **发生了什么**：第 3 轮 `query_telemetry` 第 1 页读到了 16 KB 原始点，里面包含 `18:10:00` 负轴功率 `-0.36652 kW` 和 `18:10:09` 触发峰值 **`800.0 V`**。随后模型又跑了 2 轮查第 2 页和手册。到了第 6 轮写诊断结论时，第 3 轮已经超过 `keep_recent_turns=2`，压缩器直接把第 3 轮截断成前 2,000 字符（只剩元数据表头和前两个正常点）——**模型瞬间“失忆”，看不到 `800.0 V` 和负轴功率，编造了 `570.552 V` 并得出完全相反的诊断结论！**
3. **根治方案**：在 `context.py` 中引入 **`trigger_chars` 高水位阈值**（默认 80,000 字符）+ `keep_recent_turns=8` + `preserve_tools=("load_skill",)`。只有真正接近上下文上限的超长多轮会话才触发压缩；常规 6~12 轮诊断完整保留所有证据，且已加载的 `SKILL.md` 正文永不被裁掉。
4. **核心教训**：**上下文转换（`transform_context`）只修改发给模型的视图，不修改 `Agent._history` 真值；压缩策略必须基于真实水位而不是拍脑袋截断，否则你省掉的正好是最关键的证据。**

### 动手实验 3
- 自己新建第 5 个 Skill：`src/tuagent/diagnosis/skills/motor-stall-checklist/SKILL.md`（比如针对堵转 `F07900` 的现场机械巡检清单），运行 `python -m unittest tests/test_skills.py`，观察 `SkillRegistry` 对 frontmatter 和目录名一致性的严格校验。

---

## 模块 4：领域工具设计 & RAG 工程

### 必读文件
- 遥测工具边界：[src/tuagent/telemetry/contracts.py](../src/tuagent/telemetry/contracts.py)、[events.py](../src/tuagent/telemetry/events.py)、[health.py](../src/tuagent/telemetry/health.py)
- 手册与向量检索：[src/tuagent/manual/tools.py](../src/tuagent/manual/tools.py)、[vectors.py](../src/tuagent/manual/vectors.py)

### 工业场景工具设计的 5 条硬经验
1. **给模型的工具返回必须“有界且自描述”**：遥测和手册工具都把 `ToolOutput.content` 严格压在 16 KB 以内，超长时明确返回 `content_truncated: true` 和 `follow_up`（续页 `next_cursor` 或缩窗建议），避免单次工具调用撑爆上下文。
2. **把数学计算和状态机留在确定性代码里，不要让 LLM 自己算**：事件去重锁存（`find_code_events`）、连续超限时长（`summarize_telemetry`）、状态占比（`summarize_device_health`）全在 Python/SQL 数据层算完，模型只负责“选工具 + 解读证据 + 综合推理”。
3. **区分“存储值”与“规范单位”、区分“有效零值”与“无效哨兵”**：`air_intake_temp = -200` 是无效值必须剔除，但 `speed_actual = 0`、`fault_code = '0'` 是有效业务状态。
4. **RAG 不是万金油：精确查码优先于向量检索**：问 `F30002` 走 `lookup_drive_code`（SQLite 精确匹配），绝不靠向量碰运气；无码自然语言问现象才走 `search_manual`，并且返回必须带文档号、版次、PDF 实际页码和 `sha256` 溯源。
5. **RAG 工程稳定性比算法调参更常见**：读 `manual/vectors.py` 中的 `Corpus` 文件指纹缓存、`digest` 60 秒 TTL 缓存和 `_Circuit` 熔断器——内网 Ollama 服务不稳定时，一个轻量熔断器 + 规则降级能直接把 10 秒超时雪崩变成毫秒级降级。

---

## 模块 5：反幻觉闭环——结构化证据核验

### 必读文件
- [src/tuagent/diagnosis/record.py](../src/tuagent/diagnosis/record.py)
- [src/tuagent/diagnosis/runner.py](../src/tuagent/diagnosis/runner.py) 的 `build_diagnosis_agent()`
- [tests/test_diagnosis_record.py](../tests/test_diagnosis_record.py)

### 核心思想：用“可验证工具闭环”替代“事后文本正则”
早期版本曾试图用中文正则猜测用户意图、再硬拼接报告文本，结果遇到换一种问法就误判。阶段 3 改成了真正的 Agent 工程范式：
1. 模型自己调用只读工具收集遥测与手册证据（全部自动记录在 `agent.history` 的未压缩真值里）。
2. 模型调用 `submit_diagnosis_record`，提交强类型 Pydantic `DiagnosisRecord`（每条结论都带精确 `ref`、数值、单位、时间或手册 `pdf_page` + 原文 `quote`）。
3. `verify_diagnosis_record()` 对照 `tool_receipts(agent.history)` 做确定性硬核验：
   - 数值编造（比如把 `800 V` 写成 `900 V`）→ 拒绝，返回精确报错；
   - 原始点乱填 `metric` 或引用了没查过的 `ref` → 拒绝；
   - 手册引文不是该页 `kind="cause"` 摘录的子串 → 拒绝。
4. 模型看到 `evidence_mismatch` 错误后在下一轮自动修正，直到 `accepted`，再由 `render_diagnosis_markdown()` 输出确定性报告。

**这也是为什么 `Field(description=...)` 如此关键**：在真实 DeepSeek 联调中，给 `TelemetryClaim.metric` 和 `ManualCauseClaim.quote` 补上 2 句话的精准说明后，`submit_diagnosis_record` 从“报错重试 3 次、耗时 56s”直接降到了“**1 次提交通过、耗时 33s**”。**写给模型的工具 Schema 描述，本身就是代码和 Prompt 工程的核心部分。**

---

## 模块 6：Agent Harness 工程全景

“Harness”可以理解为**包在 Agent 循环外围的测试台、护栏、仪表盘和容错基础设施**。没有 Harness，Agent 只能在 Demo 里跑；有了 Harness，Agent 才能上线调试和持续优化。

### 必读文件
- [src/tuagent/trace.py](../src/tuagent/trace.py)（观测与指标）
- [src/tuagent/session.py](../src/tuagent/session.py)（原子持久化）
- [src/tuagent/loop.py](../src/tuagent/loop.py)（预算、超时、防死循环）
- [src/tuagent/cli.py](../src/tuagent/cli.py)（交互式终端、信号中止、密钥脱敏）
- [tests/test_harness.py](../tests/test_harness.py)

### 你应该记住的 6 个 Harness 工程要点
1. **观测零侵入（Observer Pattern）**：`TraceRecorder` 不改循环逻辑，只订阅 `RunEvent` 流，通过 `compose_event_handlers` 和终端流式打印解耦共存；且 Trace 文件刻意不存 prompt/参数/正文，兼顾排障与安全。
2. **单工具超时 vs 外部取消**：`ToolExecutor` 用 `asyncio.wait_for` 抓 `TimeoutError`（记 `tool_timeout`，不中断整次 run），而外部 `CancelledError` 必须原样冒泡给循环做整批结算。
3. **总耗时与调用数预算**：`asyncio.timeout_at(self._deadline)` 防止慢模型或大量工具把一次 run 拖死；`max_tool_calls` 防止模型失控刷库；超限时依然给未执行调用补齐错误结果，保持历史合法。
4. **按工具独立防死循环**：`_track_tool_result` 在工具成功时只 `pop(name, None)` 清除自身计数，避免模型陷入“查一次成功工具 + 调一次必错工具”的交替死循环。
5. **原子写盘与严格反序列化**：`JsonlSessionStore.save()` 走“同目录临时文件 → `fsync` → 原子 `os.replace`”，且关闭 `NaN/Infinity`；任何遥测返回进入 `details` 前都必须先做 JSON 安全归一化（处理 PyMySQL 的 `Decimal`/`datetime`）。
6. **日志密钥脱敏**：看 `cli.py` 里的 `RedactKey` Formatter——只要接了真实 API，就一定要防底层 HTTP 库在报错堆栈里打印密钥。

### 动手实验 4（毕业级实战任务，建议独立手写，不让 AI 代劳）
选下面任意 1 个小需求，**自己写代码、自己写单测**，完成后跑通 `unittest` 和 `tuagent-chat`：
1. **给 `ToolExecutor` 加一个 `before_tool_call` 策略钩子**：模拟审批/黑名单机制（例如禁止调用某个高风险工具，拦截后返回 `error_code="tool_denied"`，不执行 handler）。
2. **给 `TraceRecorder` 加一个命令行分析脚本**：读取 `.local/trace.jsonl`，统计平均耗时、P95 耗时、每个工具的成功率、总 Token 消耗和估算费用。
3. **新增一个只读工具 `compare_sources`**：同时对比两张模拟表在相同时间窗口内的故障次数与最高电机温度（复用 `MemorySource` 写单测，验证它能和现有只读工具并发执行）。

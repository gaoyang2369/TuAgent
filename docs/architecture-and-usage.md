# TuAgent 系统架构与使用手册

本文档描述 TuAgent 当前已落地的完整技术架构、工具契约、Skills 体系、Harness 工程机制以及运行与验收方式。

---

## 1. 项目目录结构

```text
TuAgent/
├── pyproject.toml                       # 打包配置、可选依赖与 CLI 入口
├── README.md                            # 项目总览与快速开始
├── docs/
│   ├── architecture-and-usage.md        # 系统架构与使用手册（本文）
│   ├── agent-learning-guide.md          # Agent & Harness 源码实战学习指南
│   └── diagnosis/
│       ├── F30002.md                    # 过压诊断验收归档样本
│       └── F30002.record.json           # 对应取证收据（供离线回归校验）
├── src/tuagent/
│   ├── __init__.py                      # 通用核心公共 API 导出
│   ├── agent.py                         # 有状态会话 Agent（运行权、取消、续跑、护栏配置）
│   ├── loop.py                          # _RunLoop 核心循环（轮次、并发只读、超时/预算/防死循环）
│   ├── messages.py                      # Message / ToolCall / RunResult / _validate_history
│   ├── model.py                         # ModelProvider 协议、ModelUsage、ContextTransform
│   ├── events.py                        # RunEvent 只读事件模型
│   ├── context.py                       # compact_tool_results（水位触发 + 保留工具）
│   ├── trace.py                         # TraceRecorder 与 compose_event_handlers
│   ├── session.py                       # JsonlSessionStore（原子写入 + 严格校验）
│   ├── cli.py                           # tuagent-chat 交互式多轮 CLI
│   ├── _limits.py                       # 超时与计数参数校验
│   ├── tools/
│   │   ├── registry.py                  # ToolRegistry（register / wrap_handler / read_only / timeout）
│   │   └── executor.py                  # ToolExecutor（Pydantic 校验、单工具超时、错误归一化）
│   ├── providers/
│   │   └── chat_completions.py          # OpenAI Chat Completions 流式适配器（含 Usage 解析）
│   ├── skills/
│   │   ├── loader.py                    # SKILL.md 解析与 SkillRegistry（目录渐进式加载）
│   │   └── tools.py                     # load_skill 只读工具
│   ├── telemetry/
│   │   ├── contracts.py                 # 遥测入参 Pydantic 模型与白名单
│   │   ├── mysql.py                     # 只读事务快照 MySQLTelemetrySource
│   │   ├── data.py                      # 字段字典校验、北京时间、无效值与 Coverage
│   │   ├── query.py                     # 原始采样查询与游标分页
│   │   ├── analytics.py                 # 分桶统计与连续超限时长
│   │   ├── events.py                    # 故障/报警状态转换识别（锁存、跨窗、缺口）
│   │   ├── health.py                    # summarize_device_health 运行健康聚合
│   │   └── tools.py                     # 遥测工具注册与 16 KB 有界输出
│   ├── manual/
│   │   ├── contracts.py                 # 手册版次、范围与代码校验
│   │   ├── parser.py                    # 西门子 G120 4.2 节 PDF 解析
│   │   ├── importer.py                  # 本地 SQLite 索引导入 CLI（tuagent-import-manual）
│   │   ├── index.py                     # 只读 SQLite 查询与 ROW_NUMBER 段落标识
│   │   ├── retrieval.py                 # 关键词/概念规则检索与代码路由
│   │   ├── evidence.py                  # 中文无代码证据选择与拒答
│   │   ├── vectors.py                   # 向量建库、Corpus/Digest 缓存与 Ollama 熔断器
│   │   └── tools.py                     # lookup_drive_code 与 search_manual 注册
│   └── diagnosis/
│       ├── __init__.py                  # 诊断与装配公共入口导出
│       ├── runner.py                    # build_diagnosis_agent（多轮 Skill 装配）与 run_diagnosis
│       ├── record.py                    # DiagnosisRecord、verify_diagnosis_record、submit_diagnosis_record
│       ├── report.py                    # 工具回执配对、事件扫描与报告归档保存
│       ├── voltage.py                   # 过压完整分页拼装校验
│       └── skills/                      # 随包分发的 4 个业务 SKILL.md
│           ├── telemetry-analysis/SKILL.md
│           ├── fault-diagnosis/SKILL.md
│           ├── diagnostic-report/SKILL.md
│           └── operational-report/SKILL.md
└── tests/                               # 125 项离线单元测试 + 真实端点验证脚本
```

---

## 2. Pi Agent 核心运行时架构

TuAgent 的通用运行时参考 Pi Agent 的 `pi-agent-core` 设计，将“会话管理”、“循环推进”、“模型协议”和“工具执行”彻底解耦：

1. **会话与循环分离（`agent.py` + `loop.py`）**：
   - `Agent` 持有内存历史 `_history`、系统提示词、工具注册表与 Harness 护栏参数，同一实例一次只允许推进一个活跃 `run`。
   - 每次 `run(text)` 或 `continue_run()` 创建一个 `_RunLoop`，冻结当前工具快照（运行期间修改注册表不影响正在执行的 run）。
2. **消息投影不变量（`model.py` + `messages.py`）**：
   - 本地历史保留完整的 `ToolResultMessage`（含 `error_code` 和应用侧 `details`）。
   - 发送给模型前统一通过 `_project_message` 投影为 `ModelToolResult(tool_call_id, content, is_error)`，隔离本地详情与执行上下文。
   - `_validate_history` 强制每条 `AssistantMessage.tool_calls` 都紧跟严格按声明顺序一一配对的 `ToolResultMessage`。
3. **只读并发与串行屏障（`loop.py`）**：
   - 同一轮回复中的连续多个 `read_only=True` 工具调用通过 `asyncio.Semaphore(max_parallel_tools)` 并发执行，但结果始终**按模型声明顺序**写回历史并发出 `tool_end`。
   - 非只读工具（如 `submit_diagnosis_record`）作为串行屏障执行，确保能读取同批先前已提交的全部只读证据。
4. **严格取消与续跑（`agent.py` + `loop.py`）**：
   - 通过 `asyncio.shield` 保护收尾阶段：收到 `agent.abort()` 或外部 `Task.cancel()` 时，取消未完成工具任务并按声明顺序结算——已完成保留真实结果、运行中记 `outcome_unknown`、未启动记 `not_started`。
   - 结算后历史保持合法配对，可调用 `continue_run()` 从断点续跑而无需重复执行已完成工具。

---

## 3. 九个只读 / 核验工具

通过 `build_diagnosis_agent(...)` 一次性装配以下 9 个工具（其中 8 个为只读并发工具，1 个为串行核验提交工具）：

| 分组 | 工具名 | `read_only` | 核心职责与返回口径 |
|---|---|---:|---|
| **遥测（5）** | `get_signal_metadata` | `True` | 按 `schema + table + profile_version + field` 读取字段字典：单位、换算倍率/偏移、无效值规则、验证状态与 `source_sha256` |
| | `query_telemetry` | `True` | 读取原始 3 秒采样点（存储值 + `valid` 标记 + 点 `ref`）。支持 `mode="latest"`（配合 `limit`）与 `mode="window"`（配合 `start_ms/end_ms`、`last_seconds` 或 `cursor` 稳定分页） |
| | `summarize_telemetry` | `True` | 在数据层按分桶粒度计算规范单位下的 `min`/`max`/`mean`/`rate_per_second` 与连续超限时长（遇缺口断开），返回桶 `ref` 与覆盖质量 |
| | `find_code_events` | `True` | 按 `fault_code` 或 `alarm_code` 识别状态转换（先多取窗前 1 点），区分窗内确认新触发（`new_trigger_count`）、跨窗锁存、清除与缺口，即使列表截断也保留全窗 `latest_confirmed_trigger` |
| | `summarize_device_health` | `True` | 单次只读快照输出全窗健康摘要：RUNNING/STOPPED/FAULT 确认时长与占比、故障/报警按码统计与窗末锁存状态、关键信号规范单位极值/均值/最新值及点 `ref` |
| **手册与 RAG（2）** | `lookup_drive_code` | `True` | 精确匹配完整故障/报警码（保留 `F`/`A` 前缀与前导零），返回条目标题、适用性状态（`candidate_only` 等）及 PDF 原文页码链接 |
| | `search_manual` | `True` | 检索手册段落（默认 `hybrid_concepts` 规则检索，可选 `evidence_rrf` 向量融合试点），返回原文短摘录、段落类型、PDF 实际页码与适用范围 |
| **Skills（1）** | `load_skill` | `True` | 按名称加载对应 `SKILL.md` 的完整操作规程，实现渐进式披露 |
| **证据核验（1）** | `submit_diagnosis_record` | `False` | 接收模型提交的 `DiagnosisRecord`，对照本会话全部已提交工具回执逐项核验事件、原始点、统计桶与手册原句；不一致时返回精确报错让模型自修，通过后渲染确定性中文 Markdown |

---

## 4. 四个渐进式 Skills

业务规程以标准 `SKILL.md`（YAML frontmatter + Markdown 正文）随包分发在 `src/tuagent/diagnosis/skills/` 中。`system_prompt` 中只常驻由 `SkillRegistry.catalog_prompt()` 生成的极简目录（仅含 `name` 和 `description`），模型按用户任务按需调用 `load_skill` 加载全文：

| Skill 名称 | 适用场景 | 核心规程要点 |
|---|---|---|
| `telemetry-analysis` | 原始数据查询、窗口统计、事件计数 | 北京时间与左闭右开窗口口径、区分存储值与规范单位、无效值处理（如 `air_intake_temp=-200` / `NULL`）、覆盖与截断说明 |
| `fault-diagnosis` | 带码故障/报警诊断、无码异常排查 | 先事件定位再围绕触发时刻 `T` 取证（F30002 看 `T±30s`、F07900 看 `T-60s~T+30s`、F07011 看 `T-3h~T+30m` + `A07910`）、区分观测事实/候选原因/待核实项 |
| `diagnostic-report` | 结构化诊断记录与报告交付 | 指导模型将每个关键数值拆为独立 `telemetry_claims`、`manual_causes` 仅引用 `kind="cause"` 原文，通过 `submit_diagnosis_record` 核验后交付 |
| `operational-report` | 实时、班次、日、周设备运行报告 | 优先调用 `summarize_device_health`，按运行概况表、事件统计、关键信号汇总、数据质量与待关注项组织可追溯 Markdown 报告 |

---

## 5. 五大核心业务能力映射

1. **数据查询**：`telemetry-analysis` Skill + `get_signal_metadata` + `query_telemetry`（支持最新点与游标分页历史窗）。
2. **数据统计**：`telemetry-analysis` Skill + `summarize_telemetry` + `find_code_events`（规范单位统计、变化率、超限时长与准确事件去重计数）。
3. **故障码与手册查询**：`lookup_drive_code` + `search_manual`（精确查码不碰 MySQL，支持跨页条目保留真实 PDF 页码与文档 `sha256` 溯源）。
4. **故障诊断（带核验闭环）**：`fault-diagnosis` + `diagnostic-report` Skills + 遥测/手册工具 + `submit_diagnosis_record`（强制所有关键数值、行 ID、桶指标与手册引文与真实工具回执一致，阻断幻觉）。
5. **实时 / 周期运行报告**：`operational-report` Skill + `summarize_device_health`（单快照出状态占比、故障报警排行、信号极值均值与异常趋势 drill-down）。

---

## 6. Agent Harness 工程机制

为保障接真实大模型与真实数据库时的稳定性、可控性与可观测性，核心层与业务层内置了 7 项 Harness 机制：

| 机制 | 实现位置 | 解决的问题与行为 |
|---|---|---|
| **结构化 Trace** | `src/tuagent/trace.py` | `TraceRecorder` 作为 `EventHandler` 记录每个 run/turn/tool 的单调耗时、状态、错误码与 Token 用量，按行追加为 JSONL；刻意不记录 prompt/参数/正文以防敏感信息泄漏；支持 `compose_event_handlers` 与流式终端共存 |
| **Token Usage 统计** | `model.py`、`loop.py`、`chat_completions.py` | 透传并汇总每轮及整次 run 的 `ModelUsage(prompt_tokens, completion_tokens, total_tokens)`；适配器在 `include_usage=True` 时解析流式尾帧 `chunk.usage` |
| **单工具超时** | `tools/registry.py`、`tools/executor.py` | 支持单工具 `timeout_seconds` 和全局 `tool_timeout`（诊断 Agent 默认 `30.0s`），用 `asyncio.wait_for` 拦截超时并写回 `tool_timeout`，不与外部 `CancelledError` 混淆 |
| **Run 预算护栏** | `agent.py`、`loop.py` | `max_run_seconds`（通过 `asyncio.timeout_at` 限制单次总耗时，超时按声明顺序结算 `run_timeout`）与 `max_tool_calls`（诊断 Agent 默认 `36` 次，超额写回 `tool_call_limit`） |
| **按工具防死循环** | `loop.py` | `max_consecutive_tool_errors`（诊断 Agent 默认 `3` 次）：同一工具连续返回相同错误码达阈值时直接短路返回 `repeated_tool_error`，工具成功时仅清除自身计数（防止双工具交替绕过） |
| **水位触发上下文压缩** | `context.py` | `compact_tool_results(keep_recent_turns=8, max_chars=4000, trigger_chars=80_000, preserve_tools=("load_skill",))`：总字符数未超水位时不压缩（保护早期关键证据不被遗忘），超水位后仅裁剪旧批次超长结果并保留 `load_skill` 正文和 `tool_call_id` 配对 |
| **向量缓存与熔断器** | `manual/vectors.py`、`manual/index.py` | `Corpus` 按 SQLite 文件 stat 缓存；在线 `digest` 按 60s TTL 缓存；`_Circuit` 熔断器在 Ollama 连续 3 次瞬态失败后熔断 60s（期间快速抛 `embedding_circuit_open` 供规则降级），恢复期仅放行单次试探 |
| **原子会话持久化** | `session.py` | `JsonlSessionStore` 写入临时文件 + `fsync` + 原子 `os.replace`（含 Windows 重试），禁用 `NaN/Infinity`，加载时执行 `_validate_history` 校验，支持跨进程无缝恢复对话与证据回执 |

---

## 7. G120 模拟数据源与手册建库参考

### G120 模拟数据源（`dcma` / `g120_sim_v1`）

- 4 张白名单模拟遥测表（每 3 秒一条，滚动保留 7 天，设备名均为 `G120_SIM`）：
  - `sim_normal`：轻载正常对照（~1000 rpm，~557 V，~1.06 A，~42 °C）
  - `sim_f07900_blocked`：30 分钟一轮，电机堵转（零速高转矩后触发 `F07900`）
  - `sim_f30002_overvoltage`：30 分钟一轮，快速减速再生回馈过压（9 秒内 557 V → 800 V 触发 `F30002`）
  - `sim_f07011_overtemp`：6 小时一轮，持续过载温升（~130 °C 触发 `A07910`，~145 °C 触发 `F07011`）
- 字段字典表：`dcma.signal_metadata`（每表 32 列，遥测查询排除保留列 `actual_solution`；`air_intake_temp` 的 `-200` 与 `NULL` 计为无效值）。

### 手册导入与向量建库命令

```powershell
# 1. 导入西门子 G120 英文 List Manual（A5E33839529 / 02/2023）到本地 SQLite 索引
tuagent-import-manual .manual/g120-cu240be-2-0223-en.pdf `
  --index-dir .manual/index `
  --document-number A5E33839529 `
  --edition "02/2023" `
  --language en-US `
  --device-series G120 `
  --control-unit CU240B-2 --control-unit CU240B-2_DP `
  --control-unit CU240E-2 --control-unit CU240E-2_DP --control-unit CU240E-2_DP_F `
  --control-unit CU240E-2_F --control-unit CU240E-2_PN --control-unit CU240E-2_PN_F `
  --firmware "4.7 SP14" `
  --source-url "https://cache.industry.siemens.com/dl/files/919/109817919/att_1133702/v1/G120_CU240BE-2_list_man_0223_en-US.pdf" `
  --sha256 d6a1e4b9728de4d577b00dd5a81af761c7f57809afbe2557791d3870054912af

# 2. （可选）使用内网 Ollama 构建向量缓存，启用中文无代码试点检索
# 需配置环境变量 OLLAMA_BASE_URL 与 EMBEDDING_MODEL（默认 qwen3-embedding:8b）
tuagent-build-manual-vectors --index-dir .manual/index
```

# TuAgent 如何把一次模型调用做成可用的诊断产品

> 本文记录 2026-12-02 的源码基线。后续进展见 [Harness 任务](../progress/2026-12-07-001-harness-engineering.md) 和 [部署验证](../progress/2026-12-08-006-linux-deployment.md)。

这份指南按工具、上下文、规划、评估、监控、部署六个工程问题阅读 TuAgent，源码基线为 `5c2801f`。可以带着一个问题贯穿全文：**工程师问「3# 变频电机最近一次 F30002 触发时，母线电压是多少？请给出诊断记录」，系统凭什么把答案存进报告库？**

## 先跟一次请求走完

1. **确定谁在查哪台设备。** 工作台向 `POST /api/v1/sessions/{session_id}/runs` 发送问题。后端根据登录身份查会话，在会话锁内检查是否空闲，读取历史消息。工厂合并本次设备、时间窗覆盖值和会话默认值，根据用户 ID 与手册范围选择索引，把当前北京时间、设备别名和规则放入系统提示。它先创建状态为 `running` 的 Trace，再启动后台任务并给浏览器返回 SSE 流。 [运行入口](../../backend/app/api/v1/runs.py) · [start_run](../../backend/app/services/runtime_service.py) · [AgentFactory](../../backend/app/services/agent_factory.py)
2. **决定下一步要取什么证据。** 一次用户提问启动一个 run。run 可以有多个 turn，每个 turn 先向模型发一次请求。如果模型返回一批工具调用，循环执行它们，把结果写回历史，再发起下一轮。这里的模型可以先定位触发事件，再拿触发时刻和行 ID 查电压，最后提交记录。后一个查询依赖前一个的结果，通常要跨轮次。 [Agent 生命周期](../../src/tuagent/agent.py) · [每轮执行逻辑](../../src/tuagent/loop.py)
3. **核对数字再归档。** 仓库有一个可运行的近似案例。测试准备了触发点 **800 V**、窗口均值 **675 V**，让脚本模型把点值误填为 **900 V**。同批取证后提交，工具返回 `evidence_mismatch` 并指出 `value`。下一轮复用已有证据改回 800，得到 `accepted` 和 Markdown。这里三个数都有明确的身份，读测试时可以逐一追到 `claim_record`、`collect`、`correct`。 [故障记录与纠错用例](../../tests/test_diagnosis_record.py)
4. **把回答、归档和执行记录交给不同消费者。** 浏览器能先看到流式回答。运行结算时，后端在同一个事务写新增消息、更新 Trace 和会话统计，并从成功的提交回执生成诊断归档。事务提交后才发归档事件与运行结束事件。即使一段自由文本写得像报告，报告库的写入条件仍是对应工具返回了已接受的结构化记录。 [settle 与 execute](../../backend/app/services/runtime_service.py) · [accepted_record](../../backend/app/services/diagnosis_service.py)

以下各节讲的是当前 Web 诊断工厂 `build_diagnosis_agent` 的路径。同文件还有面向特定事件问题的 `run_diagnosis`，它可在首轮后追加复核、补读电压分页并生成交付件。这条专用路径可以单独学习，不应把它的固定复核顺序当成所有 Web 会话都会执行的步骤。 [两条诊断入口](../../src/tuagent/diagnosis/runner.py)

## 一、工具接入与调用

### 一个工具怎样从 Python 函数变成模型能调用的接口？

读 `ToolRegistry.register` 和 `ToolExecutor.execute`。注册时提供名称、说明、Pydantic 参数模型、异步处理函数，可选 `read_only` 和超时。注册表从参数模型生成 JSON Schema；Provider 将名称、说明和 Schema 编入模型请求的 `tools`。每次 run 都对注册表取快照，因此同一次运行中声明和处理函数相互对应。模型返回的是工具名、调用 ID 和 JSON 参数字符串，执行权留在本地程序。 [注册表](../../src/tuagent/tools/registry.py) · [执行器](../../src/tuagent/tools/executor.py) · [模型协议适配器](../../src/tuagent/providers/chat_completions.py)

| 默认 Web 诊断工厂注册的工具 | 解决什么问题 |
|---|---|
| `get_signal_metadata`、`query_telemetry` | 先弄清单位、缩放、无效值，再取有时间和行 ID 的原始采样 |
| `summarize_telemetry`、`find_code_events`、`summarize_device_health` | 计算分桶指标、识别新触发与延续、汇总运行状态，让模型引用程序算出的数 |
| `lookup_drive_code`、`search_manual` | 分别取得同码手册条目、可引用的短摘录及页码 |
| `load_skill` | 读取某项诊断规程的正文 |
| `update_plan`、`submit_diagnosis_record` | 提交完整规划快照、校验待归档主张；这两项串行执行 |

以 `query_telemetry` 为例，读取最近一小时的母线电压可以传下面这组参数。表名取自应用允许的设备映射，`fields` 也有字段白名单。绝对窗要求成对提供毫秒边界，采用左闭右开区间，最长七天；`last_seconds` 与绝对边界互斥。若漏掉 `mode="window"`，默认 `latest` 与时间窗冲突，执行器在访问数据源前就返回 `invalid_arguments`。业务层再通过只读事务访问独立的 `dcma`。 [时间窗与查询模型](../../src/tuagent/telemetry/contracts.py) · [遥测注册与回执](../../src/tuagent/telemetry/tools.py) · [MySQL 读取实现](../../src/tuagent/telemetry/mysql.py)

```json
{"table_name":"sim_f30002_overvoltage","mode":"window","last_seconds":3600,"fields":["dc_voltage"]}
```

### 什么能并行？失败后谁来重试？

- **执行顺序。** 相邻的只读调用可以成批运行，每个 run 默认最多同时执行 4 个。遇到串行工具就先结算前一批；开启连续错误限制时，相同工具名也会分批，以便后一次能看到前一次的错误计数。循环按模型声明顺序提交回执。即使手册先于遥测返回，随后执行的 `submit_diagnosis_record` 也能读取这一批已提交的证据。并发上限及串行标记只供调度器使用。 [并行调度](../../src/tuagent/loop.py) · [故意让第二个调用先完成的测试](../../tests/test_parallel_tools.py)
- **错误反馈。** 未注册名称、JSON 不合法、字段冲突、处理超时、处理函数抛异常，分别得到 `unknown_tool`、`invalid_json`、`invalid_arguments`、`tool_timeout`、`tool_exception` 等回执。模型可以在下一轮更正参数、缩小查询范围或解释缺哪些证据。诊断工厂默认单工具超时 30 秒，每 run 最多 18 轮、36 次获准调用；同工具连续 3 次返回相同错误码后，再调它会被短路为 `repeated_tool_error`。达到调用预算时返回 `tool_call_limit`，模型仍有机会基于已有证据回答。这些阈值是诊断工厂值，直接构造通用 `Agent` 有不同默认值。 [工厂参数](../../src/tuagent/diagnosis/runner.py) · [预算与错误计数测试](../../tests/test_harness.py)
- **自动重试与降级有明确范围。** 遥测 MySQL 建连遇到 2002/2003 时，事务尚未开始，等待 0.25 秒再连一次。Web 配了向量检索时，允许向量出错后退回规则排序，回执记录实际模式与原因。合法查询返回 `no_results` 表示没检到，和向量服务错误在语义上不同。通用工具执行器对每次已批准的调用调度一次处理函数。 [连接重试](../../src/tuagent/telemetry/mysql.py) · [检索降级分支](../../src/tuagent/manual/tools.py) · [Web 注入条件](../../backend/app/services/manual_runtime.py)

### 哪些地方防重复，哪些地方由人确认？

同会话运行中重复发起请求会得到 `409 SESSION_BUSY`，先前的 run 结束后再次发送相同问题仍会新建 run。`tool_call_id` 用于配对调用与回执；同一个调用 ID 可以在不同轮次或运行中出现。文件上传另有同域 SHA-256 去重，在进程内准入锁内判重，重复上传返回 `409 DUPLICATE_RESOURCE`。这些行为分别解决并发互斥、消息配对和文件重复，诊断提交接口未提供跨请求的通用幂等键。 [运行注册表](../../backend/app/services/runtime_service.py) · [文件去重](../../backend/app/services/manual_service.py) · [重复 ID 回归](../../backend/tests/test_plan_events.py)

产品允许人停止运行、确认删除手册、核实报告里的待查项。后端还会复核操作者权限。诊断工具集中没有写设备参数或下发控制命令的处理函数，也没有“模型申请一次危险操作 → 挂起 → 人签批 → 原地继续”的审批状态机。`pending_checks` 是报告内容，`accepted` 表示结构化引用通过程序核验。 [删除手册交互](../../frontend/src/pages/ManualsPage.tsx) · [核验工具与报告字段](../../src/tuagent/diagnosis/record.py)

## 二、上下文管理

### 同一条回执，哪些信息给谁看？

| 层次 | 实际保存或发送的内容 |
|---|---|
| 工具输出 | `ToolOutput.content` 是给模型的字符串，`details` 可保存更丰富的结构化结果。遥测先按 16 KiB 的模型视图预算裁行、桶或事件，再给出截断标志、游标或缩窗提示。 |
| 会话历史 | SDK 保存用户消息、助手文本与调用参数、工具回执及 `details`。Web 用设备别名整理部分工具的 `content`，保留证据主键及原始 `details`。 |
| 本轮模型请求 | 每轮把历史投影成模型消息，工具结果投影包含 `content`、错误标志和调用 ID。随后才对本次请求做长历史压缩。 |
| 核验与归档 | 核验工具从 `agent.history` 调用 `tool_receipts`，按调用 ID 配对，解析**写入历史时的 content**。后端判定是否归档，则读提交工具回执的 `details_json.status` 和已接受的记录。 |

这个区别决定了出错后怎么补证据。若 800 V 曾在一条历史回执的正文里，只是后来离开了模型的可见前缀，核验器仍能查到它。如果那一行在工具生成正文时就被裁掉，仅存在于 `details`，核验器不会翻出这行来证明模型的猜测。此时应查更窄的窗或按游标取下一页，让证据进入可引用的回执。 [工具视图裁剪](../../src/tuagent/telemetry/tools.py) · [Web 视图整理](../../backend/app/services/tool_sanitizer.py) · [tool_receipts](../../src/tuagent/diagnosis/report.py) · [归档提取](../../backend/app/services/diagnosis_service.py)

**长会话怎样缩短。** 工厂配置 `compact_tool_results(keep_recent_turns=8, max_chars=4000, trigger_chars=80_000, preserve_tools=("load_skill",))`。计算的是消息正文和工具参数字符串的字符数。超过阈值后，保留最近八个**带工具调用的助手批次**，较早的长工具回执保留约 4,000 字符的前缀并注明原长。用户提问、助手文本、调用参数、调用 ID 和已加载 Skill 的回执保留。变换只产生发给模型的副本。因为触发值按字符计且有保留项，它不能保证请求总在供应商的 Token 窗口以内。 [压缩算法](../../src/tuagent/context.py) · [边界及历史完整性测试](../../tests/test_context_and_session.py)

**规程按需加载。** 系统提示预置四个 Skill 的目录，以及工厂的通用输出纪律。模型可按任务加载故障诊断、遥测分析、诊断记录或运行报告的详细规程。`load_skill` 从已注册目录按名称读取，单份正文最多返回 16,384 字符并标记截断。这样一条手册知识问答无需先装入全部报告写作规程。 [Skills 加载器](../../src/tuagent/skills/loader.py) · [加载工具](../../src/tuagent/skills/tools.py) · [诊断规程实例](../../src/tuagent/diagnosis/skills/fault-diagnosis/SKILL.md)

### 手册检索怎样决定把哪段文字放回上下文？

1. **缩小候选范围。** Web 从全局索引和当前用户的私有索引中选择可见范围。`lookup_drive_code` 精确找带前缀和前导零的代码。再按提供的设备系列、文档号、版次、语言、控制单元及固件信息约束范围。存在多个适用版次时可以返回 `ambiguous_version`，让调用方补充条件；只有文档范围可确认时，回执保留较弱的适用性标记。 [Web 手册路由](../../backend/app/services/manual_runtime.py) · [手册条件与引用](../../src/tuagent/manual/tools.py)
2. **在范围内排序。** `search_manual` 的默认 SDK 模式 `hybrid_concepts` 使用词与领域概念规则。例如“母线过压原因”可匹配中英文母线、过压概念，原因段落得到意图加分，标题含相反概念“欠压”的候选可被排除。Web 具备向量服务配置时会选用 `rrf`。通过资格筛选后，两路排序按段落累加 `权重 / (k + 名次)`，让在多路靠前的段落获得较高融合分。这里的融合发生在单个索引内。 [规则打分](../../src/tuagent/manual/retrieval.py) · [候选筛选与融合](../../src/tuagent/manual/tools.py)
3. **构造模型实际可见的摘录。** 每条命中带短摘录、文档、版次、页码与适用状态。`limit` 默认 4，范围 1～8。两个可见索引都有结果时，Web 对各自已排好的命中交替取项，依引用与内容去重，再截至请求上限。模型下一轮从工具消息读这些摘录。若要把手册原因写进诊断记录，系统还要求精确条目与原因段落同码、同文档版本和适用状态，并核对文档哈希、页码及引文子串。 [参数上限](../../src/tuagent/manual/contracts.py) · [跨索引合并](../../backend/app/services/manual_runtime.py) · [手册主张核验](../../src/tuagent/diagnosis/record.py)

**长期保存与取回。** CLI 指定 `--session` 后，用有版本头的 JSONL 保存消息，先写同目录临时文件并 flush、fsync，再替换旧快照；恢复时验证调用和结果是否配对。Web 则在结算时写业务库，下次进入**同一会话**会按序还原历史。手册是跨会话可检索的文档知识，报告是可按条件查询的业务归档。工厂未接入自动提炼用户偏好、跨会话搜索历史经历并注入 Prompt 的长期记忆。 [CLI 会话存储](../../src/tuagent/session.py) · [Web 历史映射](../../backend/app/services/session_service.py) · [报告查询](../../backend/app/services/diagnosis_service.py)

## 三、任务规划与执行

**谁来拆步骤。** 工厂提示多步任务先提交 3～6 步中文计划。对开头的问题，一种合理拆法是「定位最近一次新触发 → 按行读取电压 → 查同码手册原因 → 提交记录」。模型选择步骤与工具；`update_plan` 只校验并返回一次完整快照，包含目标、唯一的步骤 ID、标题、状态和可选详情。Schema 允许 1～8 步，状态取 `pending / in_progress / done / skipped / failed`。模型写了“完成”只说明它提交了这个进度；核验器仍会逐条检查诊断主张。代码也没有按计划 ID 调度子任务或强制所有状态按顺序转换。 [规划模型与工具](../../src/tuagent/diagnosis/plan.py) · [工厂提示](../../src/tuagent/diagnosis/runner.py)

**状态怎样传递。** 下一轮的模型从历史读规划回执和取证回执。例如，`find_code_events` 会区分窗口内新触发和从窗口前延续的故障，并给出 `latest_confirmed_trigger`。模型可以拿其中的时间戳与行 ID 精确查样本，避免把窗口内的最大电压误写为触发点电压。前端则走另一条路径：后端在 `tool_end` 后检查成功的完整规划回执，重新验证结构才发 `plan_update`。工作台用事件即时更新面板，重新打开会话时可以从消息还原；旧历史缺少显式规划时，可以按工具调用展示步骤。 [事件状态机](../../src/tuagent/telemetry/events.py) · [SSE 投影](../../backend/app/services/run_events.py) · [前端历史投影](../../frontend/src/lib/conversationView.ts)

**执行一半点停止会怎样。** 假设模型一次提出五项调用，前两项还在并行调度。用户主动停止或服务端观察到 SSE 断开，会触发 `agent.abort()`。循环等待子任务清理，保留已完成的回执，给已启动但结果不明的调用补 `outcome_unknown`，给尚未启动的补 `not_started`。若因整次运行截止而中止，错误码为 `run_timeout`。这样每个已经写入历史的调用都有对应结果，下一次模型请求才具有合法的对话结构。这些标记也提醒读者：取消等待不能证明外部操作已撤销。 [断连处理](../../backend/app/api/v1/runs.py) · [批次结算](../../src/tuagent/loop.py) · [取消中的五项调用示例](../../tests/test_parallel_tools.py)

**哪些断点可以继续。** `continue_run()` 只接受合法历史，末尾须为用户消息或已结算的工具结果批次。例一，模型发出有效回答前断流，会话尾部仍可能是用户消息。例二，取证后中止，尾部是配对齐全的工具回执。Web 的 `POST /api/v1/sessions/{id}/continue` 会从已保存的历史新建一次 run，产生新的 run ID，模型根据已知结果决定下一步。上一轮已经完整回答时，继续讨论应发送新的用户消息。 [续跑条件](../../src/tuagent/loop.py) · [Web 续跑与事务结算](../../backend/app/services/runtime_service.py) · [断连与恢复集成测试](../../backend/tests/test_conversations.py)

**事务回滚的边界。** Web 开始时先提交运行中的 Trace，结束时才统一写本次新增消息、归档与终态。结算事务失败时回滚，并另行尝试把 Trace 标记为 `persistence_error`。若进程在结算前突然退出，不能从内存里的某个工具调用精确接续，也可能留下 `running` 记录。手册建库有自己的恢复方式：按索引目录加锁，在临时目录构建，再发布索引；显式重建时可将上个进程遗留的任务标失败并新建任务。这两套恢复机制服务于不同数据。 [运行结算](../../backend/app/services/runtime_service.py) · [建库任务](../../backend/app/services/manual_jobs.py) · [索引发布](../../backend/app/services/manual_storage.py)

## 四、效果评估

评估前先确定“成功”的单位。如果问的是“错写 900 V 会不会入库”，可以通过给定输入、检查回执来回答。如果问的是“换一个模型后，面对新故障的工程师有多大概率拿到正确诊断”，即使所有单元测试都通过，也还需要带参考答案的端到端任务和对照运行。

| 仓库里的证据 | 能回答的问题 | 如何解读 |
|---|---|---|
| [脚本模型与离线测试](../../tests/fakes.py)、[证据核验回归](../../tests/test_diagnosis_record.py) | 当模型返回指定调用时，系统会不会拒绝错源、错值、错时间或错引文？ | 模型的行为已写在脚本里。断言证明程序行为，无法估算真实模型第一次就选对工具的概率。 |
| [手册题集](../../tests/manual_eval/questions_v2.json)、[冻结协议](../../tests/manual_eval/protocol_v2.json)、[评分脚本](../../tests/manual_eval/evaluate_v2.py) | 给定手册语料，改变检索策略，模型可见的证据有没有改善？耗时和误收怎样变化？ | v2 共 48 题，10 道开发题、38 道当时的盲测题，限定具体手册、版次、固件和语言。协议固定语料及评测条件，正式比较关闭规则降级。已公开的盲测题可用于回归，再调参后需另留新题验证泛化。 |
| [真实全栈验收](../evidence/web-platform/phase-5/2026-12-01-005-phase-5-final-acceptance.md) | 从浏览器到真实模型、业务库和归档，是否实际跑通过一次？ | 当时的一次验收观察到 7 轮、11 次工具调用、19 条消息、1 份归档，累计 155,203 Token。输入包含模拟设备遥测和合成测试 PDF。这是单次观测值。 |

### 用盲测数据学会读指标

38 道盲测题中，36 道搜索、2 道精确查码。搜索题包括 24 道可回答题、10 道困难负例、2 道适用范围题。下表的两个分母分别衡量“应当找得到”和“不该给出证据”的任务。耗时统计覆盖所有尝试的搜索调用，按协议排除预热和精确查码。 [原始盲测汇总与逐题输出](../../tests/manual_eval/blind_results_v2.json)

| 实验组 | 前 5 条命中所需段落 | 前 5 条摘录足以支持答案 | 困难负例误收 | 搜索 P95 |
|---|---:|---:|---:|---:|
| `default` | 1/24 | 0/24 | 3/10 | 10.573 ms |
| `fusion` | 16/24 | 9/24 | 0/10 | 1,221.521 ms |
| `rerank` | 16/24 | 9/24 | 0/10 | 11,317.847 ms |

`hit5` 看所需段落是否进入可见前五，`support5` 还要求实际返回的 `ToolOutput.content` 含有每组所需的、经 PDF 核验的完整证据文本。因此 `fusion` 的 16 次命中只有 9 次交付了足够的文字。再看 `rerank`，首位命中从 `fusion` 的 9/24 升至 14/24，但前五证据充分数仍为 9，P95 增长约 10 秒。是否获益取决于产品关心首条展示，还是关心模型能否在有限证据和等待时间内作答。实验组名称描述冻结的评测配置；当前 Web 路由的实际选择应查工厂。 [指标定义](../../tests/manual_eval/protocol_v2.json) · [冻结实验组](../../tests/manual_eval/freeze_v2.json) · [Web 检索配置](../../backend/app/services/manual_runtime.py)

**换一版 Prompt，今天能怎么比较？** 检索已有固定题集、逐例结果、误拒/误收、响应延迟和候选策略比较。整条诊断链已经能提供轮数、工具数、耗时与供应商报告的 Token，但仓库尚缺把它们连接成端到端质量评测的流程。可以用开头的问题理解还差什么：给两版相同的设备、固定时窗、手册和模型，逐题独立判定是否找对触发、拿对行和值、引用对页、缺证时是否正确说明；再比较通过题数/全部题数，以及每题轮数、耗时、Token。工具选择准确率还需要定义可接受工具集合或路径，不能把“工具执行没报错”计为“选对了工具”。这是可以基于现有组件设计的实验，仓库未给出这组端到端 A/B 成绩。

## 五、运行监控与问题定位

同一项诊断有三份可观察资料。**SSE** 服务于正在等待的用户，按 Web 运行 ID 和递增 `sequence` 发送文本增量、调用、结束状态，空闲时默认 15 秒发一次心跳；`tool_end.summary` 只取结果正文的前 240 个字符。**Trace** 服务于看时间与用量的人，`TraceRecorder` 用单调时钟记录 run、turn、tool 的起止及错误码，并用实际执行区间记录并行工具耗时；相互重叠的工具时长不能直接相加当成墙钟耗时。**会话消息** 保存工具参数、回执和已提交的回答，供恢复历史与查证。 [SSE 桥接](../../backend/app/services/run_events.py) · [TraceRecorder](../../src/tuagent/trace.py) · [会话消息映射](../../backend/app/services/session_service.py)

**如果用户说“刚才一直在转，最后没报告”，可以这样沿线排查。**

1. 用当前用户身份查 `GET /api/v1/traces?session_id=…` 找到 run ID，再查 `GET /api/v1/runs/{run_id}/trace`。列表、计数和累计 Token 都受用户与会话范围约束，分页不会改变汇总范围。当前工作台展示规划面板，历史版本的 Trace 瀑布图已下线。 [Trace 接口](../../backend/app/api/v1/traces.py) · [归属与汇总逻辑](../../backend/app/services/diagnosis_service.py)
2. 看 run 状态及错误码，再沿 `spans_json.turns[].tools[]` 找具体轮和调用。单工具 `tool_timeout` 可能出现在最终成功的运行中；`run_timeout` 指向整个 run 的期限；`model_stream_incomplete` 表示未收到模型的终态回复。只有 `text_delta` 也不足以证明最后的助手消息已提交。 [循环分支](../../src/tuagent/loop.py) · [流式协议回归](../../tests/test_provider.py)
3. 若 run 已完成但没有归档，读该会话消息，按助手批次和 `tool_call_id` 配对。先查有没有 `submit_diagnosis_record`，再看是否 `evidence_mismatch`，最后查已接受回执是否结算成功。若错误指出“引文不在同页 cause 摘录中”，应核对 `lookup_drive_code` 的版本和 `search_manual` 的页码、摘录，不必先改整个系统提示。 [核验器](../../src/tuagent/diagnosis/record.py) · [事务与错误事件](../../backend/app/services/runtime_service.py)

**能回放到什么粒度？** 历史消息可以重建已提交的工具交互和规划，Trace 可查看各轮与工具的执行跨度。Trace 自身不复制 Prompt 正文、工具参数或模型回答；一次请求使用的完整系统提示、压缩后的精确输入、每个流分片和供应商内部状态也未作为可重放快照持久化。CLI 可选 `--trace` 追加每次执行的 JSONL，与 `--session` 的对话快照分开存放。设备页 `/monitor` 轮询的是设备信号与故障事件，和观察 Agent 运行是两个问题。 [Trace 存储](../../src/tuagent/trace.py) · [CLI 参数与存储](../../src/tuagent/cli.py) · [设备监控实现](../../frontend/src/pages/MonitorPage.tsx)

**Token 的统计口径。** Web 请求供应商在流末尾返回 usage，适配器只接受完整的整数计数。SDK 将有 usage 的各轮累加；完全未返回时 SDK 可保留空值，Web 投影及结算将缺失用量映射为 0。因此数据库里的 0 不能单独证明免费，部分轮次缺数也会低估总量。累计输入包含各轮重新发送的历史，155,203 不能解释为单轮上下文长度。 [Provider 用量读取](../../src/tuagent/providers/chat_completions.py) · [Web Token 映射](../../backend/app/services/run_events.py)

## 六、部署上线、并发与成本

| 工程问题 | TuAgent 当前的做法 | 实际边界 |
|---|---|---|
| 请求如何进系统？ | Nginx 对外提供 SPA 和 `/api/` 代理，SSE 关闭缓存与响应缓冲、使用 HTTP/1.1，读超时 600 秒；后端单独设置诊断运行期限。 | 代理超时解决连接等待，Agent 期限解决一次执行何时停止。Nginx 路径还要正确转发 Range 才能按页读 PDF。 [Nginx 配置](../../deploy/nginx.conf) |
| 如何承接并发？ | 一个 ASGI 进程可以交错处理多个会话，同一会话只允许一个活跃 run；只读工具有单 run 并发上限，手册建库按索引目录串行。 | run 注册表、会话锁和建库任务表中的活动任务映射都在内存。增加 worker 会让各进程各自判断“空闲”。SSE 使用进程内无界队列，也没有跨用户统一的模型并发配额。 [运行注册表](../../backend/app/services/runtime_service.py) · [事件队列](../../backend/app/services/run_events.py) · [建库锁](../../backend/app/services/manual_jobs.py) |
| 模型被限流怎么办？ | Web 复用异步模型客户端，适配器向所选模型发流式请求；底层客户端未恢复、异常冒到运行循环时，run 以 `model_error` 失败。符合历史边界的任务可显式继续。 | 应用没有单独识别 429 并按用户排队、跨请求协调退避或切备用模型。底层 SDK 自身的请求行为和应用级限流要分开判断。手册的向量降级只影响检索。 [工厂](../../backend/app/services/agent_factory.py) · [Provider](../../src/tuagent/providers/chat_completions.py) · [运行循环](../../src/tuagent/loop.py) |
| 如何约束费用？ | 按 run 限轮数、工具数和总时长（Web 默认 180 秒），裁剪过大的工具结果、压缩旧回执，并按 run 和 session 统计已回报 Token。 | 这些是间接约束。仓库未接入模型价目、金额结算、每用户日/月额度或按 Token 消耗实时硬停。同样的 7 轮，重复传入很长的历史，消耗可以大不相同。 [Web 配置](../../backend/app/core/config.py) · [诊断默认值](../../src/tuagent/diagnosis/runner.py) |
| 怎样启动、升级和回滚？ | Compose 编排前后端及可选的业务 MySQL，命名卷保存业务数据和文件。启动脚本等待业务库、执行 `alembic upgrade head` 后启动服务；SQL 迁移提供 downgrade。 | 应用需单实例、单 worker。首版迁移如果回退到 base 会删表。数据库迁移回退、旧版应用发布、模型/Prompt 灰度是三件事，仓库只提供前者的脚本与部署说明，缺少分流、观察和自动回滚的发布链路。 [Compose](../../docker-compose.yml) · [启动脚本](../../deploy/start_backend.py) · [部署与回滚说明](2026-12-01-001-deployment.md) |

**上线验证到哪一步？** 仓库留有本机浏览器、真实模型和数据库的全栈验收，以及容器配置静态核验。Docker 构建、代理运行和重启后的持久化仍待在 Docker 主机实测。另一次真实库只读基准中，热缓存 overview 的 10 次最大值为 96.00 ms；一笔 1 小时事件查询用了 5,368.70 ms，其中连接与事务启动用了 5,336.46 ms。这个例子解释了为什么总耗时变大时值得先拆段计时。这里测的是遥测读取，不能拿来估计模型生成延迟或生产并发容量。 [部署验收](../evidence/web-platform/phase-5/2026-12-01-005-phase-5-final-acceptance.md) · [真实库基准与逐次样本](../evidence/v3.2-realtime-monitor/2026-12-01-021-monitor-dcma-benchmark.md)

## 维护时，改动会落在哪一层？

- **换模型。** 核心循环只要求 Provider 接收 `ModelRequest`，产出 `ModelTextDelta` 和终态 `ModelReply`。兼容现有 Chat Completions 协议的服务可在应用工厂配置；协议形态不同就实现适配器。一个必须守住的边界是参数分片：适配器按索引拼好 ID、名称与参数并收到合法终态后，循环才允许执行工具。已有测试模拟流断在“参数看起来已完整”的位置，检查工具没有被意外执行。 [模型协议](../../src/tuagent/model.py) · [适配器测试](../../tests/test_provider.py)
- **加工具。** 在所属领域定义参数模型和 handler，注册进诊断工厂；只读性质和超时由工具作者显式指定。若要让新指标支撑正式归档，还要在核验器里说明哪个回执字段能证明它、如何核对来源、时间、单位和值，并补上“引用正确但数值错误”的反例。仅把新工具名称列入 Prompt，模型无法获得 Schema，归档器也无法验证新证据。 [工厂注册](../../src/tuagent/diagnosis/runner.py) · [核验规则](../../src/tuagent/diagnosis/record.py)
- **改写报告或展示流程。** 报告规程在 Skill 中，结构化核验与 Markdown 渲染在 SDK，运行归属与事务在后端，规划展示在前端。比如把“触发点电压”改成“窗口最大电压”，应先明确要验证的是点还是统计量，调整查询和引用；只改展示文案会让同一个数字承载两个含义。可以对照现有交付件里分别标注的触发时刻、行 ID、电压取样范围与覆盖情况。 [诊断记录规程](../../src/tuagent/diagnosis/skills/diagnostic-report/SKILL.md) · [仓库中的 F30002 示例报告](../diagnosis/F30002.md)

## 可以自己验证的三组实验

从仓库根目录执行，使用装好项目依赖的 Python。后端命令使用项目现有 Windows 虚拟环境。这些用例使用脚本模型、测试数据或临时业务库，可以在离线条件下学习。

```powershell
python -m unittest discover -s tests -p test_diagnosis_record.py -v
python -m unittest discover -s tests -p test_parallel_tools.py -v
backend/.venv/Scripts/python.exe -m pytest backend/tests/test_conversations.py backend/tests/test_plan_events.py -q
```

1. 在第一组读 `test_model_corrects_submission_and_reuses_saved_evidence`。先预测 900 V 会被哪一层拒绝，再看 `evidence_mismatch` 的字段和后续 `accepted`。同一用例末尾从 JSONL 恢复后只提交记录就能复用证据。 [核验用例](../../tests/test_diagnosis_record.py)
2. 在第二组读 `test_overlap_barriers_and_ordered_commit`，分别写下“处理函数完成顺序”和“历史回执顺序”。再读同文件取消测试，看五个调用如何分成一个成功、两个结果未知、两个未启动，以及续跑后哪些处理函数被再次执行。 [并行与取消用例](../../tests/test_parallel_tools.py)
3. 在第三组对照 `test_settlement_is_atomic` 与 `test_plan_update_requires_successful_valid_receipt`。前者检查业务库的一致性，后者检查前端能把什么当成已生效的规划。两种断言分别守住落盘与展示的边界。 [事务用例](../../backend/tests/test_conversations.py) · [规划事件用例](../../backend/tests/test_plan_events.py)

## 尚未实现或尚待验证

| 对应问题 | 目前缺少的部分 |
|---|---|
| 工具调用 | 跨请求幂等键、外部副作用去重与补偿、工具级人工审批后恢复。当前产品的设备访问限定为只读取证。 |
| 上下文 | 精确 Token 窗口预算、自适应摘要、跨会话提炼并自动检索长期记忆。已有同会话持久化和手册检索。 |
| 规划执行 | 步骤依赖调度、持久化的逐步检查点、进程崩溃后的精确续跑、通用撤销。现有续跑依赖已经结算的历史。 |
| 效果评估 | 面向整次诊断的固定任务集、工具选择标注、多次真实模型对照、质量与成本联合回归。现有定量对照主要在手册检索层。 |
| 运行监控 | 精确模型请求与分片回放、跨服务分布式追踪、基于服务指标的告警。现有 Trace 与消息足以排查许多调用和结算问题。 |
| 部署上线 | 分布式会话锁与任务队列、全局限流、金额配额、灰度发布与自动回滚。容器运行态、长时间多用户负载和生产恢复演练仍缺验收证据。 |

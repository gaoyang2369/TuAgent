# 会话管理、运行控制与 SSE

[API 通用约定与接口目录](2026-11-30-009-api-contract.md) · 路径前缀 `/api/v1`

## 3. 会话管理接口（Sessions）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/sessions` | 获取当前用户的会话列表（支持 `?q=&page=1&page_size=20`） |
| `POST` | `/api/v1/sessions` | 新建会话（可指定 `title`, `default_source`, `default_window_mode`, `default_last_seconds`, `default_start_ms`, `default_end_ms`, `manual_scope`） |
| `GET` | `/api/v1/sessions/{session_id}` | 获取会话详情 + 完整消息历史（含工具调用与回执摘要）+ 关联诊断记录列表 |
| `PATCH` | `/api/v1/sessions/{session_id}` | 更新会话标题、默认设备源、默认时间窗或手册检索范围 |
| `DELETE` | `/api/v1/sessions/{session_id}` | 软删除/归档会话（若会话正在运行，先触发中止） |
| `POST` | `/api/v1/sessions/{session_id}/reset` | 清空会话历史消息并重置上下文 |

会话列表使用统一分页结构，按更新时间倒序排列，`q` 对标题做字面子串匹配。会话详情中的 `messages` 按 `seq_no` 升序排列，`diagnosis_records` 返回诊断摘要。删除会话返回 204，之后访问该会话返回 404。归档和重置均保留诊断记录、Trace 与历史累计 Token。

时间窗模式支持 `last_seconds`、`range`、`none`。v3 Stage B 起，新会话默认 `default_window_mode="none"`、`default_last_seconds=null`、工程角色采用 `manual_scope="all"`，游客采用 `"global"`。没有显式时间窗时由 Agent 按问题采用查询/排查最近 1 小时、运行报告最近 24 小时，目标设备缺失时简短询问。既有会话配置与 PATCH 字段保持兼容。固定窗口使用毫秒时间戳和左闭右开区间，最长 7 天。PATCH 切换模式会清除原模式的参数，对同一模式的局部更新按合并后的参数校验。

### 3.1 工作台历史分页

无查询参数的详情维持原响应。工作台用同一路径，指定 `turns=10`（1～50）。返回 SessionInfo、原始 `messages`、`older_cursor`、`latest_cursor` 和 `replaced`。总数 `message_count` 为全会话已提交条数。工作台无需传输全部归档目录，完整详情仍提供 `diagnosis_records`，归档正文及手册原文沿用各自鉴权接口。

- 首屏取最后 N 个用户轮。轮从 user 至下一 user 之前，含所有续跑及完整工具批次。单轮再长也不切割。末轮可仅有用户输入或截至一批已提交回执。旧数据无 run_id 也按用户轮划分。
- 游标由服务返回，客户端原样传递。格式为 `seq_no:run_id`，旧消息用 `seq_no:legacy-id`（id 为消息主键）。边界排他，结果按 seq_no 升序。例：两轮序号 1～5、6～10，`?turns=1` 得 6～10，`older_cursor` 指向 6，`latest_cursor` 指向 10。
- `?turns=1&before=6%3A...` 向前取一轮，得 1～5，返回更早游标，到头为 null。上翻页 latest_cursor 为 null，保留客户端原尾游标。期间新增消息随后按尾游标同步。
- `?turns=10&after=10%3A...` 用于结算和手动刷新，一次返回锚点之后所有新提交消息，可从已完成的批次末尾接续同一轮。无变化返回空列表和原尾游标。保留原更早游标。增量不按 turns 截断，长时间离开后宜重新打开首屏。空会话两个游标均为 null。
- before 与 after 互斥且需要 turns。格式错误、before 不在用户轮首、after 拆分调用和回执返回 400 VALIDATION_ERROR。reset 可复用序号，锚点消失或身份变化时返回新首屏及 `replaced=true`，整体替换。其余响应为 false。仅在同一会话同一次加载中按序号去重合并。切换、重置、账号变化使在途响应失效。
- 每页先校验本人、活跃状态、默认设备和全部保留历史（包括页外设备和私有权限），他人或归档 404，本人撤权 403。游标不授予权限。Agent 从原库恢复全历史，模型输入及检查点协议不变。

---

## 4. Agent 流式对话与运行控制（Runs & SSE 协议）

### 4.1 接口清单

| 方法 | 路径 | Content-Type | 说明 |
|---|---|---|---|
| `POST` | `/api/v1/sessions/{session_id}/runs` | 响应 `text/event-stream` | 发送用户问题并开启流式诊断运行 |
| `POST` | `/api/v1/sessions/{session_id}/continue` | 响应 `text/event-stream` | 中止或未完成状态下显式调用 `agent.continue_run()` 续跑 |
| `POST` | `/api/v1/runs/{run_id}/abort` | `application/json` | 中止当前用户正在进行的运行（调用 `agent.abort()`） |
| `GET` | `/api/v1/runs/{run_id}/trace` | `application/json` | 获取单次运行的 Trace 详情（各轮耗时、并行工具瀑布图数据、Token 消耗） |

### 4.2 发起运行请求体（`POST /api/v1/sessions/{session_id}/runs`）
```json
{
  "prompt": "分析 sim_f30002_overvoltage 最近 1 小时的停机故障原因，并给出结构化诊断报告。",
  "override_source": "sim_f30002_overvoltage",
  "override_window": {
    "mode": "last_seconds",
    "last_seconds": 3600
  },
  "manual_scope": "all"
}
```
> `override_source` / `override_window` / `manual_scope` 均为可选字段，不传则沿用会话默认配置。

运行和重置遇到活跃任务时返回 JSON 错误 `409 SESSION_BUSY`。续跑要求历史以用户消息或已结算的一批工具回执结束，否则返回 `400 VALIDATION_ERROR`。缺少模型密钥时返回 `503 MODEL_UNAVAILABLE`。这些校验先于 SSE 响应。

Phase 2 使用单个 ASGI worker 管理活跃 Agent。每个运行的 UUID 同时用于 SSE、abort、消息关联及 Trace 查询；除心跳外，事件序号按发送顺序递增。消息、会话统计、终态 Trace 与诊断记录提交后，服务端才发送 `diagnosis_record` 和 `run_end`。断连会触发中止，随后可以通过会话详情和 Trace 查询结算结果。

**Stage K 的轮次持久化与恢复**。每个已完成轮次的助手消息及配对工具回执在下一次模型调用前提交。会话详情可立即读到本轮消息、用量与已接受的归档。流上的归档通知仍按原有结算顺序发送。单 Worker 启动时将遗留 `running` Trace 标记为 `failed / process_interrupted`。历史末尾是用户消息或已结算的工具回执时，客户端可用 `POST /sessions/{session_id}/continue` 创建一次新运行，从已提交历史继续。首轮尚未提交就崩溃时，该轮输入与工具执行结果可能尚未持久化。

**Stage M 的运行准入与慢连接**。运行与续跑共用配额检查及限流器，已完成的同键重放可直接读取。默认全局并发 20、每用户并发 2、每用户每分钟 10 次。新运行检查此时已落库的用量，已获准的运行可在随后结算时跨过日限额。Web 模型在首个可见分片前最多重试两次，分片发出后中断以 `model_stream_incomplete` 收敛。SDK 可注入备用提供者，Trace 的每轮 `model_name` 记录提供者返回或装配时指定的模型名。

实时队列默认容纳 512 帧。慢连接积压时优先保留启动、工具结束和规划更新，序号可能跳号；客户端可在结算后读取会话完整消息。队列耗尽后按序读取持久化归档通知、错误与 `run_end`，这些结算帧不与实时分片争抢容量。

**运行与续跑的幂等请求**。两个 POST 端点均接受可选 `Idempotency-Key`，值为 1～128 个可见 ASCII 字符（区分大小写，排除空格），CORS 允许此头。不传时每次按普通新请求处理。键的作用域为当前用户与会话。指纹覆盖操作类型、去首尾空白并统一 CRLF 的 prompt、显式非空覆盖参数，按键名排序后取 SHA-256。重试时，服务端先校验会话归属，再查原运行。

| 同一作用域中的情况 | HTTP 和响应 |
|---|---|
| 新键 | 正常执行，响应原有 SSE |
| 同键同指纹，原运行仍在执行 | `409 SESSION_BUSY`，`error.details.run_id` 为原运行 ID |
| 同键不同指纹，包括跨 runs / continue 复用 | `409 IDEMPOTENCY_CONFLICT` |
| 同键同指纹，原运行已结束 | `200 text/event-stream`。使用原 run_id，从 sequence 1 开始，`run_start.replayed=true`；返回仍保留的最终正文、该运行的归档、失败时的 error 及 run_end |

重放中的 `usage` 为原运行的已记账用量，服务端不创建模型请求或新增用量。会话重置已清除的正文及用户已删除的归档均不会在重放中恢复。对中断运行重发原键可读取其失败终态，发起续跑应使用新键。成功和错误响应均回传 `X-Request-Id`。

v3 Stage B 每次构建 Agent 注入设备显示名映射、精确到秒的当前 `Asia/Shanghai` 时间与默认窗/澄清规则。`AGENT_MAX_RUN_SECONDS` 默认 180.0 秒，必须为正且有限；超时按既有 `run_timeout` 错误与运行结算协议处理。

运行时 `global` 读取 `storage/manuals/global/index`，目录没有已发布索引时使用 `DEFAULT_MANUAL_INDEX_DIR` 的基线。`private` 仅读取当前用户的索引。`all` 同时查询两者，交替合并并去重摘录。相同代码命中不同版次时，`lookup_drive_code` 返回 `ambiguous_version`，指定文档编号或版次后可获取唯一回执。

### 4.3 SSE 事件流协议（与 `tuagent.events.RunEvent` 映射）

每条事件遵循标准 SSE 帧格式：
```text
event: <event_name>
data: <json_payload>

```

| SSE `event` | 来源 | `data` JSON 结构 | 前端处理建议 |
|---|---|---|---|
| `run_start` | `RunEvent("run_start")` | `{"run_id":"...", "session_id":"...", "sequence":1, "started_at":"..."}` | 锁定发送按钮，记录 `activeRunId` 供“停止生成”按钮使用 |
| `turn_start` | `RunEvent("turn_start")` | `{"run_id":"...", "sequence":2, "turn":1}` | 创建新思考轮次节点 |
| `text_delta` | `RunEvent("text_delta")` | `{"run_id":"...", "sequence":3, "turn":1, "delta":"根据遥测数据..."}` | 追加到当前助手消息的流式 Markdown 缓冲 |
| `assistant_tool_calls` | `RunEvent("message")` (AssistantMessage 含 calls) | `{"run_id":"...", "sequence":4, "turn":1, "tool_calls":[{"id":"call_1","name":"find_code_events","arguments":"{...}"}]}` | 在对话流中渲染待执行的 ToolCall 卡片列表 |
| `tool_start` | `RunEvent("tool_start")` | `{"run_id":"...", "sequence":5, "turn":1, "tool_call_id":"call_1", "tool_name":"find_code_events"}` | 卡片切换为“执行中”加载态 |
| `tool_end` | `RunEvent("tool_end")` | `{"run_id":"...", "sequence":6, "turn":1, "tool_call_id":"call_1", "tool_name":"find_code_events", "duration_ms":42.5, "is_error":false, "error_code":null, "summary":"..."}` | 卡片切换为成功/失败态，展示耗时与可折叠摘要 |
| `plan_update` | `update_plan` 成功完成且完整 JSON 回执通过规划 schema 校验 | `{"run_id":"...", "sequence":7, "turn":1, "goal":"检查设备", "steps":[{"id":"1", "title":"读取运行状态", "status":"in_progress", "detail":null}]}` | 更新规划目标与步骤；按本次完整规划替换，不从工具参数推断成功 |
| `turn_end` | `RunEvent("turn_end")` | `{"run_id":"...", "sequence":8, "turn":1, "usage":{"input_tokens":1200,"output_tokens":340,"total_tokens":1540}}` | 更新本轮 Token 统计 |
| `diagnosis_record` | 服务端提取 `submit_diagnosis_record` 核验结果 | `{"run_id":"...", "record_id":"...", "record":{...DiagnosisRecord...}}` | 自动弹出/刷新右侧「诊断证据卡」与关联遥测波形 |
| `run_end` | `RunEvent("run_end")` | `{"run_id":"...", "sequence":18, "status":"completed", "error_code":null, "duration_ms":6420.1, "usage":{...}, "can_continue":false}` | 结束流式状态；若 `status="cancelled"` 且 `can_continue=true` 显示“继续生成”按钮 |
| `error` | 服务端运行异常 | `{"run_id":"...", "code":"PROVIDER_ERROR", "message":"模型调用超时"}` | 展示错误提示条并解锁输入框 |
| `ping` | 服务端心跳（每 15s） | `{"ts":1732980000}` | 防止代理空闲断连，前端忽略 |

`plan_update` 为增量事件类型，在对应 `tool_end` 后立即推送，不等待本轮最终回答；沿用同一递增 `sequence`。步骤状态为 `pending`、`in_progress`、`done`、`skipped`、`failed`。失败、取消、缺失或非法回执不推送规划事件；既有 `tool_start`、`tool_end` 等事件与字段保持不变。SDK observer 仅投影回执 content，因此后端解析与规划工具 details 等价的完整 JSON，而非 240 字摘要。

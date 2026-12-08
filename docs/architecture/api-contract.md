# 前后端 API 与 SSE 协议契约（API Contract v1）

所有接口均以 `/api/v1` 为前缀。除 `/auth/register`、`/auth/login`、`/auth/refresh` 与 `/health` 外，其余接口均需携带请求头：
```http
Authorization: Bearer <access_token>
```

---

## 1. 统一响应与错误规范

### 1.1 成功响应
直接返回清晰的资源 JSON（RESTful 风格），分页列表统一使用：
```json
{
  "items": [],
  "total": 42,
  "page": 1,
  "page_size": 20
}
```

### 1.2 错误响应（所有 4xx / 5xx 统一结构）
```json
{
  "error": {
    "code": "SESSION_CONFLICT",
    "message": "当前会话已有正在运行的诊断任务，请等待完成或先中止。",
    "request_id": "req_8f9a1c2d"
  }
}
```

核心错误码约定：
| HTTP Status | `error.code` | 说明 |
|---|---|---|
| 400 | `VALIDATION_ERROR` | 请求参数校验失败 |
| 401 | `UNAUTHORIZED` / `TOKEN_EXPIRED` | 未登录或 Access Token 过期（前端自动触发 `/auth/refresh`） |
| 403 | `FORBIDDEN` | 角色权限不足（如非 admin 操作全局手册） |
| 404 | `NOT_FOUND` | 资源不存在或**不属于当前用户**（防 IDOR：统一返回 404 不泄露他人资源是否存在） |
| 409 | `SESSION_BUSY` / `DUPLICATE_RESOURCE` | 会话正在运行中，或用户名/邮箱/同域 PDF SHA-256 重复 |
| 422 | `MANUAL_IMPORT_INVALID` | PDF 元数据或页码格式不合法 |
| 429 | `RATE_LIMITED` | 全局或用户并发已满，或用户滚动 60 秒内启动次数达到上限。响应头 `Retry-After` 给出建议等待秒数 |
| 429 | `QUOTA_EXCEEDED` | 当前用户当日累计 Token 或估算金额达到配额 |
| 503 | `MODEL_PRICE_UNAVAILABLE` | 已启用金额限额，请求模型缺少计费单价 |
| 500 | `INTERNAL_ERROR` | 服务端未预期错误 |
| 503 | `DATABASE_UNAVAILABLE` | 健康检查无法连接应用业务库 |

---

## 2. 认证与用户接口（Auth & Users）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/v1/health` | 公开 | Phase 1 检查业务库连通性，成功返回 `{"status":"ok","checks":{"app_database":"ok"}}` |
| `POST` | `/api/v1/auth/register` | 公开 | 注册游客账号（`username`, `email`, `password`, `display_name`） |
| `POST` | `/api/v1/auth/login` | 公开 | 登录，返回 `access_token`、`refresh_token` 与 `user` 基本信息 |
| `POST` | `/api/v1/auth/refresh` | 公开 | 使用 `refresh_token` 轮换签发新的 `access_token` + `refresh_token` |
| `POST` | `/api/v1/auth/logout` | 登录用户 | 吊销当前 `refresh_token` |
| `GET` | `/api/v1/users/me` | 登录用户 | 获取本人资料、权限、设备范围与资源计数 |
| `GET` | `/api/v1/admin/users` | `admin` | 分页查看用户列表、角色、启停状态、负责设备及当日配额摘要（`quota`），顶层附带系统默认配额 `quota_defaults` |
| `PUT` | `/api/v1/admin/users/{user_id}/devices` | `admin` | 全量替换负责设备，接收 `table_names`，返回 `user_id` 和 `assigned_devices` |
| `PATCH` | `/api/v1/admin/users/{user_id}` | `admin` | 修改用户 `role` 或 `is_active` 状态 |
| `GET` | `/api/v1/users/me/quota` | 登录用户 | 本人当日用量、有效配额与余额 |
| `PATCH` | `/api/v1/admin/users/{user_id}/quota` | `admin` | 部分更新指定用户配额，返回更新后的当日用量与有效限额 |
| `GET` | `/api/v1/admin/usage/summary?day=YYYY-MM-DD` | `admin` | 默认 UTC 当日，按用户及模型聚合（附 `username` / `display_name`） |

配额响应含 `day`、`daily_token_limit`、`daily_cost_limit_usd`、`max_concurrent_runs`、`used_tokens`、`estimated_cost_usd`、`remaining_tokens` 和 `remaining_cost_usd`。PATCH 可提交三个限额字段中的任意组合：省略保留原值，显式 `null` 恢复部署默认值。金额限额为 `0` 或 Token 限额为 `0` 时关闭对应限额检查（不限额），对应余额返回 `null`；为正数时按 UTC 当日累计用量校验，归零返回 `429 QUOTA_EXCEEDED`。并发覆盖范围为 `1～255`。

管理员汇总返回 `{day, items}`，每项含 `user_id`、`username`、`display_name`、`model_name`、`runs`、`failed_runs`、`error_rate`、输入/输出/总 Token（`input_tokens`、`output_tokens`、`total_tokens`）及 `estimated_cost_usd`。错误率为 failed 运行数除以该组运行总数。

用户列表中每项的 `quota` 使用同一 UTC 当日口径。`overrides` 回显三个原始覆写值，继承项为 `null`。只要其中一项有值，`is_custom` 即为 `true`。分页根的 `quota_defaults` 提供三个限额的部署默认值。

用量按 Run 的 UTC 开始日期归属，包含运行中已提交的检查点。检查点与终态以供应商上报的累计输入、输出用量，按启动时配置的每百万 Token 美元单价重算至六位小数。部署可通过 `MODEL_PRICING_JSON` 设置模型对应的 `input`、`output` 单价。缺少价目的旧记录及仅按 Token 准入的未定价运行，估算费用记 0。Trace 详情与列表均返回 `estimated_cost_usd`。

登录成功响应示例：
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "refresh_token": "rt_9a8b7c...",
  "token_type": "bearer",
  "expires_in": 1800,
  "user": {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "username": "zhangsan",
    "email": "zhangsan@example.com",
    "display_name": "张三",
    "role": "engineer"
  }
}
```

---

### 2.1 Phase 1 调用约定

- 每个响应均回传 `X-Request-Id`，错误体的 `error.request_id` 与其一致。客户端可传 1～64 字符的 ASCII 字母、数字、点、下划线或连字符。缺失、非法或命中凭证过滤时，服务端生成 `req_` 加 UUIDv4 十六进制串。有效的 W3C v00 `traceparent` 提供 32 位十六进制 Trace ID，缺失或非法时记录为 `null`。
- 跨域允许列表必须使用明确 origin，不允许通配符。CORS 暴露 `X-Request-Id`、`Accept-Ranges`、`Content-Range`、`Content-Length` 与 `Content-Disposition`，供鉴权 PDF 和 Markdown 导出读取。
- 注册返回 `201` 和用户信息。用户名最长 64 字符，不能包含空白或 `@`，密码长度为 8 至 256 字符。`display_name` 省略时使用用户名。登录请求在 `username` 字段中填写用户名或邮箱。
- 刷新和登出的请求体均为 `{"refresh_token":"..."}`。同一刷新令牌并发提交时只有一个请求能成功。登出成功返回 `204`，已签发的 Access Token 在有效期内仍需通过账号启用状态检查。
- `GET /users/me` 在用户信息中附带 `stats`，包含 `session_count`（未归档会话）、`diagnosis_record_count`、`private_manual_count`。三项均按当前用户统计。
- 管理员列表接受 `page`（默认 1）、`page_size`（默认 20，上限 100）和 `q`（匹配用户名、邮箱或展示名）。管理员尝试禁用自己或降低自己的角色时返回 `403 FORBIDDEN`。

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

---

## 5. 工业遥测直连接口（Telemetry — 只读）

直接复用 `src/tuagent/telemetry/`，为前端设备选择、波形绘制与健康看板提供低延迟数据：

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/telemetry/overview` | 返回当前账号可访问设备的最新实时快照（状态、活跃故障/报警、核心与全量物理量、在线延迟态）及短缓存窗口事件摘要 |
| `GET` | `/api/v1/telemetry/sources` | 返回可用设备源列表（`sim_normal`、`sim_f07900_blocked`、`sim_f30002_overvoltage`、`sim_f07011_overtemp`）及其描述与字段版本 |
| `GET` | `/api/v1/telemetry/sources/{table_name}/metadata` | 返回信号字段清单、单位与中文说明（复用 `get_signal_metadata`） |
| `GET` | `/api/v1/telemetry/sources/{table_name}/series` | 获取指定时间窗的波形时序数据（Query: `fields=dc_voltage,speed_actual`, `start_ms`, `end_ms` 或 `last_seconds`, `max_points=500`） |
| `GET` | `/api/v1/telemetry/sources/{table_name}/events` | 获取窗口内 `fault_code` / `alarm_code`（支持 `all` 单次合并扫描）触发与持续事件（用于 ECharts `markLine`/`markArea` 标注） |
| `GET` | `/api/v1/telemetry/sources/{table_name}/health` | 获取设备健康摘要（复用 `summarize_device_health`） |

设备列表返回 `{"items": [...]}`，每项含 `device_id`、`display_name`、`description`、`model_series`、`table_name`、`profile_version`。四台设备按上述表名顺序对应 `DEV-01`～`DEV-04`、`1# 变频电机`～`4# 变频电机`，`model_series="SINAMICS G120"`，`description` 等于设备显示名，不包含故障类型提示；`table_name` 保留用于接口兼容与内部选源。

元数据的 `fields` 数组沿用 SDK 字典字段，包括 `field_name`、`description`、`canonical_unit`、`scale_factor` 与 `offset_value`。只读元数据按数据源实例及 `(table_name, profile_version)` 在内存缓存 600 秒，过期重新读取；失败不缓存，也不回退到过期值。返回副本以防调用方污染缓存，鉴权与字段版本校验保持有效；曲线、事件与健康数据不使用该缓存。`overview` 复用同一元数据缓存，冷读或过期时使用当前快照只读事务读取字典，不额外开启四个事务；快照本身仍每次读取。

曲线、事件及健康接口的时间窗均为左闭右开，默认最近 3600 秒，最长七天。`last_seconds` 与 `start_ms`、`end_ms` 互斥。曲线的 `fields` 为 1～12 个不同的数值或状态字段，`max_points` 为 10～2000，默认 500。数值按字典换算，缺测返回 `null`。北京时间使用带 `+08:00` 的 ISO 8601 字符串。降采样优先保留首尾、各数值字段极值和触发行，剩余名额均匀取点。独立的 `fault_markers` 保留 SDK 确认的触发点；`markers_truncated` 表示底层事件列表已达上限。

`events` 接受 `code_field=fault_code|alarm_code|all`（默认 `fault_code`）与可选 `target_code`。单字段模式保持既有结构：返回 `events`、`new_trigger_count`、`latest_confirmed_trigger` 与覆盖信息。`all` 在同一个只读事务内，先点查最新前驱时间，再用一个 `SampleWindow` 范围扫描同时读取两种报码（包含该时间戳的全部重复行），分别运行 SDK `_EventScan`，保留窗口前延续、采样断档、跳码、重复时间戳冲突与窗口末端未清除语义。

`all` 响应包含身份字段、`code_field="all"`、`requested_range`、`fault_events`、`alarm_events`、`events` 与 `events_truncated`。两个子报告各自保留完整单字段扫描结构；顶层 `events` 为两者的事件合并，按 `(trigger 或 first_observed).timestamp_ms` 倒序排列，每项额外携带 `code_field`，同一时间戳故障在报警之前。顶层 `events_truncated` 为任一子报告发生截断（每类最多保留 1000 条）；统计次数不受返回列表截断影响。`target_code` 在 `all` 下对两类事件都做精确码筛选，不做前缀推断；空串、`"0"`、超过 50 字符及非法 `code_field` 返回 `400 VALIDATION_ERROR`。

`overview` 需要 `CurrentUser` JWT 鉴权，接受整数 `summary_window_seconds=300..86400`（默认 `3600`），非法参数返回 `400 VALIDATION_ERROR`。响应为 `read_at_ms`、`read_at_beijing`、`summary_window_seconds` 与按 `device_registry.DEVICES` 排序的 4 项 `items`：

- 每项含 `table_name`、`device_id`、`display_name`、`model_series`；设备显示名不含“模拟/仿真”或故障类型提示，表名仅保留作兼容选源标识。
- 每次请求在一个只读事务中分别点查四台设备最近七天内的最新一行（查询上界允许读取时刻之后 60 秒，`limit=1, newest_first=True`），快照不缓存。`latest_timestamp_ms` / `latest_time_beijing` 表示样本时间，`lag_seconds=max(0, read_at_ms-latest_timestamp_ms)/1000`；`online_status` 为 `online`（≤15 秒）、`delayed`（>15 且 ≤60 秒）或 `offline`（>60 秒或无样本）。无样本时延迟、时间、状态及信号值均为 `null`。
- `status`、`fault_code`、`alarm_code` 保留最新有效值；`active_fault` / `active_alarm` 为有效非 `"0"` 代码，否则 `null`。`signals` 含全部 18 个 `NumericField` 及 `control_word`、`status_word`、`system_run_time`；先按 `valid_value()` 过滤（包括 `air_intake_temp == -200`），数值与运行时长再按字典 `scale_factor` / `offset_value` 换算，转换失败或非有限结果为 `null`，控制字/状态字保留有效存储值。
- `recent_summary` 含 `fault_trigger_count`、`alarm_trigger_count`、`latest_fault`、`latest_alarm`。最近项为 `{code, timestamp_ms, time_beijing}` 或 `null`，计数与最近项沿用 SDK 的已确认新触发口径（从 `"0"` 转为非零，不把窗口前延续、未知前驱或跳码计为新触发）。摘要窗口为读取时刻之前的左闭右开区间。
- 摘要使用线程安全的 15 秒进程内 TTL 缓存，按数据源实例及窗口秒数隔离；并发冷请求合并扫描，返回深副本，过期立即丢弃。冷读每台设备仅扫描一次双字段窗口；所有设备及事务退出成功后才缓存，失败不缓存且不回退过期值。缓存命中仍实时读取快照，因此数据库不可用时返回错误。

以上两项能力已于 v3.2 Stage H 实现；完整响应示例见 [realtime-monitor-spec.md 第 4 节](realtime-monitor-spec.md#4-后端增量-api-契约backend)。`health` 返回 SDK 的 `status_breakdown`、`signal_stats`、`fault_summary` 和 `alarm_summary`。字段、版本或窗口无效返回 `400 VALIDATION_ERROR`，遥测配置或连接故障返回 `503 TELEMETRY_UNAVAILABLE`。

`GET /series` 响应示例（直接适配 ECharts）：
```json
{
  "table_name": "sim_f30002_overvoltage",
  "profile_version": "g120_sim_v1",
  "requested_range": { "start_ms": 1732976400000, "end_ms": 1732980000000 },
  "downsampled": false,
  "fields": [
    { "name": "dc_voltage", "unit": "V" },
    { "name": "speed_actual", "unit": "rpm" }
  ],
  "points": [
    { "id": 1001, "timestamp_ms": 1732978100000, "time_beijing": "2024-11-30T22:48:20.000+08:00", "dc_voltage": 540.2, "speed_actual": 1480.0 }
  ],
  "fault_markers": [
    { "code": "F30002", "code_field": "fault_code", "timestamp_ms": 1732978123000, "time_beijing": "2024-11-30T22:48:43.000+08:00" }
  ]
}
```

---

## 6. 诊断报告归档接口（Diagnoses）

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/v1/diagnoses` | 分页检索当前用户的诊断归档（支持 `?table_name=&primary_code=&subject_type=&q=`） |
| `GET` | `/api/v1/diagnoses/{record_id}` | 获取单份完整 `DiagnosisRecord` 与 `markdown_report` |
| `GET` | `/api/v1/diagnoses/{record_id}/export` | 导出诊断报告（`?format=markdown`，响应 `Content-Disposition: attachment`） |
| `DELETE` | `/api/v1/diagnoses/{record_id}` | 删除当前用户的某条诊断归档 |

诊断列表的 `q` 匹配标题和摘要，列表返回摘要字段，详情返回 `record_json` 和 `markdown_report`。Markdown 导出文件名为 `{record_id}.md`。Trace 列表支持可选 `session_id`（非空，最长 36 字符），在 Service 层的 `user_scoped_query` 上叠加 SQL 过滤；分页 `total` 与 `usage` 的 `input_tokens`、`output_tokens`、`total_tokens` 均按相同条件汇总，且汇总不受分页大小影响。不传时保持当前用户全部运行统计；不存在或属于他人的会话返回空列表、零计数与零用量，管理员也不能跨用户读取私有 Trace。单次详情中的 `spans_json` 保留各轮及工具的单调时钟起止时间（秒）与 `duration_ms`，可相对本次运行的 `start` 绘图。

---

## 7. PDF 手册上传与知识库接口（Manuals）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/v1/manuals` | 登录用户 | 列出当前用户可见手册（所有 `scope=global` + 自己的 `scope=private`） |
| `GET` | `/api/v1/manuals/resolve` | 登录用户 | 按 `document_number` 与可选 `edition` 三级解析可在线预览原件（精确元数据 → 基线 `sha256` 桥接当前用户可见手册 → 内置基线受控原件） |
| `GET` | `/api/v1/manuals/baseline/{sha256}/file` | 登录用户 | 流式返回经基线索引核验的内置基线 PDF 原件（`application/pdf`，支持 HTTP Range 请求） |
| `POST` | `/api/v1/manuals/inspect` | 登录用户（需 `manual:manage_private`） | 上传前轻量解析 PDF 元数据与基线指纹，返回建议预填字段与基线同源标记（不落盘、不建库） |
| `POST` | `/api/v1/manuals/upload` | 登录用户（`scope=global` 需 `admin`） | `multipart/form-data` 上传 PDF 并创建异步建库任务，立即返回 `202 Accepted`（含 `manual_id` 与 `job_id`） |
| `GET` | `/api/v1/manuals/{manual_id}` | 可见权限 | 查看手册元数据与最近一次建库任务详情 |
| `GET` | `/api/v1/manuals/{manual_id}/jobs` | 可见权限 | 查看该手册的历史异步建库任务与进度 |
| `POST` | `/api/v1/manuals/{manual_id}/rebuild` | 私有仅本人，全局仅管理员 | 手动触发重新建库或重建向量索引 |
| `GET` | `/api/v1/manuals/{manual_id}/file` | 可见权限 | 流式返回 PDF 原件（`application/pdf`，支持 HTTP Range 请求以加速 PDF.js 按页加载） |
| `DELETE` | `/api/v1/manuals/{manual_id}` | 私有仅本人，全局仅管理员 | 删除手册文件并更新对应隔离索引 |

`POST /api/v1/manuals/upload` 表单字段（`multipart/form-data`）：
- `file`: PDF 文件（必填，扩展名 `.pdf` 且校验魔数 `%PDF-`，大小上限默认 100MB）
- `scope`: `"private"`（默认）或 `"global"`（仅 `admin` 允许）
- `document_number`: 如 `"A5E03379753"`（必填）
- `edition`: 如 `"04/2018"`（必填）
- `language`: 默认 `"en"`
- `device_series`: 如 `"G120_SIM"`（必填）
- `control_units`: 逗号分隔或 JSON 数组，如 `["CU240E-2"]`
- `firmware_versions`: 逗号分隔或 JSON 数组，如 `["V4.7 SP10"]`
- `page_start` / `page_end`: 可选，1-based 闭区间页码（留空则自动探测 PDF 4.2 节书签）
- `build_vectors`: 布尔值，默认 `true`。配置 `OLLAMA_BASE_URL` 和 `EMBEDDING_MODEL` 后构建向量。关闭或未配置时使用规则检索，`has_vectors=false`。

上传和重建均返回 202，响应含 `manual_id`、`job_id`、`manual` 和 `job`。重建可传查询参数 `build_vectors=false`；相同手册已有活动任务时返回 `409 MANUAL_JOB_ACTIVE`。状态轮询使用详情的 `latest_job` 或 `/jobs` 的 `items`（最新在前）。任务依次报告 `pending/0`、`parsing/20`、`indexing/60`、可选 `embedding/80` 和 `succeeded/100`；失败时手册与任务均含 `error_message`。

列表支持 `page`、`page_size`、`scope`、`status`、`device_series`，以及匹配文件名、文档编号和版次的 `q`。各列表项同样含 `latest_job`。私有手册的所有操作均限本人，管理员也受此限制；游客仅可读取全局手册，工程师可读取全局及本人私有手册，只有管理员能上传、重建或删除全局手册。

PDF 原件以 `application/pdf` 内联返回。请求 `Range: bytes=0-15` 返回 206 和 `Content-Range: bytes 0-15/{文件字节数}`，越界返回 416。PDF.js 读取引用时须携带 Bearer 凭据。手册引用 URL 使用部署配置 `PUBLIC_API_BASE_URL` 加受鉴权的文件路径和 `#page=N`。删除已索引手册时同时清理段落、词项及该域的旧向量文件。剩余手册可立即使用规则检索，重建其中任一本即可恢复该域向量。

---

## 8. 监控与管理员统计接口（Traces & Admin）

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| `GET` | `/api/v1/traces` | 登录用户 | 查看当前用户的运行 Trace 列表与累计 Token 统计 |
| `GET` | `/api/v1/runs/{run_id}/replay` | 归属人或管理员 JWT | 逐轮脱敏回放 |
| `GET` | `/api/v1/metrics` | 抓取令牌或管理员 JWT | Prometheus 文本指标 |
| `GET` | `/api/v1/admin/overview` | `admin` | 全局总览统计（用户数、会话数、诊断数、手册数、近 7 日 Token 与平均耗时趋势） |

总量字段为 `user_count`、`session_count`（含归档会话）、`diagnosis_count` 和 `manual_count`。`last_7_days` 包含运行数 `run_count`、用量 `total_tokens` 和七项 `daily`。按运行开始的 UTC 自然日归组，含当天，升序排列。每日返回日期、运行数、Token 数与已结束运行的平均耗时 `avg_duration_ms`；当天无已结束运行时平均耗时为 `null`。

### 8.1 模型回放与请求关联

`GET /api/v1/runs/{run_id}/trace` 的详情含 `request_id`、`trace_id`。每个 `spans_json.turns[]` 记录从发起模型调用至首个文本分片或终态回复的 `ttft_ms`、到流关闭的 `model_duration_ms`，以及两种事件合计的 `stream_chunks`。模型未产生首包时 TTFT 为 null，未发起调用时模型耗时也为 null。只有终态回复的调用计一个分片。幂等重放回传本次 HTTP 请求 ID，已有 Trace 仍关联原始请求。

部署时设置 `ENABLE_RUN_FLIGHT_RECORDER=true` 可录制新运行，默认关闭。成功读取返回 `{"run_id":"…","turns":[…]}`，每轮包含轮号、系统提示 SHA-256、压缩后消息及角色、工具数、回复文本与工具调用、结束原因、供应商用量、模型时间、分片数和错误详情。记录会遮盖配置凭证、常见密钥格式及敏感字段。系统提示仅保存摘要。关闭、未录制、过期或其他工程师访问均返回 404，未登录返回 401。

回放文件位于 `STORAGE_DIR/traces/{user_id}/{run_id}.jsonl.gz`，保留期 `FLIGHT_RECORDER_RETENTION_DAYS` 默认 7 天，按文件最后写入时间计算。录制开启时启动清理并每小时复查，读取时也检查有效期。

### 8.2 Prometheus 抓取

使用 `Authorization: Bearer <METRICS_TOKEN>` 或管理员访问令牌。空配置仅允许管理员。无有效凭据返回 401，普通用户 JWT 返回 403。进程级活跃运行数随注册表实时变化，完成计数、用量、已定价费用和模型/工具直方图在运行结算时发布，同键重放不重复计数。模型标签使用默认模型名或价目表条目，其余归入 `other`。

- `tuagent_active_runs`、`tuagent_runs_total{status,error_code,model}`。
- `tuagent_llm_ttft_seconds{model}`、`tuagent_llm_turn_duration_seconds{model}`、`tuagent_tool_duration_seconds{tool_name,is_error}`。
- `tuagent_telemetry_db_connect_seconds` 含只读快照启动，`tuagent_telemetry_query_seconds{op}` 记录 metadata、samples、history_page 的读取，`tuagent_telemetry_query_timeouts_total` 统计查询超时。
- `tuagent_tokens_total{model,direction}` 按 input/output 累加，`tuagent_estimated_cost_usd_total{model}` 以美元计。

参考规则涵盖运行失败率、模型轮次 P95、遥测查询超时和滚动 24 小时费用。部署时按实际业务预算调整美元阈值。[告警模板](../../deploy/alerts.yml)

## v5.0 权限范围

`GET /users/me` 返回能力列表 `permissions`、当前可访问设备 `allowed_sources`，以及工程师的 `assigned_devices`。管理列表包含各用户保留的设备分配。游客可查询全设备遥测和全局手册，工程师只可查询负责设备。诊断归档同时校验本人归属与设备范围。所有管理员自降级及自停用请求返回 403。完整权限矩阵、会话与手册规则见[设备隔离规范](rbac-device-scope-spec.md)。

## Web 语音（v5.2.1）

配置、ASR 与 TTS 共用按登录用户计数的独立 60 秒窗口。超限返回 `429 RATE_LIMITED` 和 `Retry-After` 秒数。唤醒票据单独限流。诊断仍由会话 runs 接口处理。

| 路径 | 输入及结果 |
|---|---|
| GET `/api/v1/voice/config` | 返回 `enabled`、`asr_available`、`asr_provider`（`local_sherpa`/`openai`）、`kws_mode`（`server_ws`/`server_asr`）、`tts_mode`（`disabled` 默认，启用服务端合成时为 `server`）、`wake_words`、`max_audio_bytes`。 |
| POST `/api/v1/voice/wake/ticket` | 鉴权用户换取 30 秒一次性 WebSocket 唤醒票据，返回 `ticket`、`expires_in`、`sample_rate`（16000）、`channels`（1）、`encoding`（`pcm_s16le`）；未启用后端流式 KWS 时返回 503 `VOICE_KWS_UNAVAILABLE`。 |
| WS `/api/v1/voice/wake/ws?ticket=...` | 消费一次性票据建立实时唤醒流（每用户最多 1 条活跃连接）。客户端发送 16kHz Int16 PCM 二进制帧及 `{"type":"reset"|"ping"}` 文本帧；服务端推送 `ready`、`wake`（含 `keyword`）、`pong`、`error`。票据无效关闭码 `4401`，重复连接顶替旧连接关闭码 `4409`。 |
| POST `/api/v1/voice/asr` | multipart 字段 audio，支持 audio/wav、webm、ogg、mpeg。返回 text、raw_text 和识别耗时 duration_ms。空音频、格式或大小不符返回 400。 |
| POST `/api/v1/voice/tts` | 后端可选扩展。语音总开关、`VOICE_TTS_ENABLED`（默认 false）或凭据未就绪时返回 503 `VOICE_TTS_UNAVAILABLE`。JSON 字段 text、可选 sanitize（默认 true）。净化后校验字符上限，成功返回 audio/mpeg 流。 |

云 ASR/TTS 认证失败返回 502 `VOICE_{ASR|TTS}_AUTH_FAILED`，余额或额度不足返回 502 `VOICE_{ASR|TTS}_QUOTA_EXHAUSTED`，上游限流返回 429 `RATE_LIMITED` 和 `Retry-After`，网络故障或超时返回 504 `VOICE_{ASR|TTS}_TIMEOUT`，其他上游错误返回 502 `VOICE_{ASR|TTS}_FAILED`。关闭服务、缺少凭据或本地识别器不可用时返回 503 `VOICE_ASR_UNAVAILABLE` / `VOICE_TTS_UNAVAILABLE`。本地 ASR 只接受 16 kHz 单声道 16 位 PCM WAV，格式不符返回 400。语音配置及密钥覆盖顺序见 [语音技术规范](web-voice-interaction-spec.md)。

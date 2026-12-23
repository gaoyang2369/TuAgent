# 5. 工业遥测直连接口（Telemetry — 只读）

[API 通用约定与接口目录](2026-11-30-009-api-contract.md) · 路径前缀 `/api/v1`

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

以上两项能力已于 v3.2 Stage H 实现；完整响应示例见 [监控规范第 4 节](2026-12-01-005-realtime-monitor-spec.md#4-后端增量-api-契约backend)。`health` 返回 SDK 的 `status_breakdown`、`signal_stats`、`fault_summary` 和 `alarm_summary`。字段、版本或窗口无效返回 `400 VALIDATION_ERROR`，遥测配置或连接故障返回 `503 TELEMETRY_UNAVAILABLE`。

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

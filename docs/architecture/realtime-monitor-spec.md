# TuAgent 实时监控与告警可视化面板技术规范（v3.2 Monitor）

> **状态**：已确认（产品决策见 [ADR-010](../product/product-decisions.md#adr-010v32-实时监控与告警可视化面板--独立监控页四维触发条件分层波形下钻与工作台双向联动)）
> **实施验收**：2026-12-01 Stage H～I 及 P0/P1 功能精修已完成；见 [后端验收](../evidence/v3.2-realtime-monitor/realtime-monitor-stage-h-verification.md) 与 [完整验收、真实库基准及截图](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md)。真实库热缓存 overview 最大 96.00ms，1h all_events 四设备中位数均低于 100ms；部分事件请求存在长尾，逐次延迟目标尚未全部满足。
>
> **目标范围**：跨越 `backend/`（轻量只读遥测聚合接口）与 `frontend/`（独立 `/monitor` 实时监控页、ECharts 双联同步波形与事件标注、工作台双向联动）。
>
> **工程红线（遵循 `AGENTS.md`）**：
> - **`src/tuagent/` 严禁反向依赖 `backend/` 或 `frontend/`**；核心 SDK 契约与既有 145 项离线单测保持 100% 兼容（本次原则上不修改 `src/tuagent/`，仅复用其只读遥测模块）。
> - **遥测库 `dcma` 严格只读**，严禁写入任何业务表；本次**无需任何数据库迁移或业务库表结构变更**。
> - 所有新增与既有 `/api/v1/telemetry/*` 接口必须继续通过 `CurrentUser` JWT 鉴权；全站对外一律使用设备台账显示名（`1#～4# 变频电机` / `DEV-01`～`DEV-04`），严禁暴露 `sim_*` 表名、故障剧透标签或“模拟/仿真”字样。
> - **不引入新 npm 或 Python 重型依赖**，复用现有 `React 19 + TypeScript + Tailwind CSS v4 + ECharts 6 + Lucide` 与自研原语组件。

---

## 1. 总体定位与视觉美学约束

### 1.1 路由定位（为何独立成页）
- v3（ADR-008）已下线 `/workspace` 窄右栏内的旧波形 Tab，避免挤压 `860px` 对话阅读区并与「分析规划面板」抢占空间。
- 本次新增一级路由 **`/monitor`（实时监控）**，挂载在左侧 `56px` 图标轨第二位（顺序：`诊断工作台 /workspace` → `实时监控 /monitor` → `PDF 知识库 /manuals` → `诊断报告库 /reports` → 管理员 `管理后台 /admin`），并同步注册至 `Ctrl+K` 快捷命令面板。
- 视觉风格严格延续 **Swiss Industrial Minimalism · Light（冷白精密风）**（见 [frontend-redesign-spec.md](frontend-redesign-spec.md)）：
  - 画布 `--bg-canvas`、卡片 `--bg-surface`、`1px solid var(--border-subtle)` 发丝边框、等宽数值 `tabular-nums`、`JetBrains Mono` 故障/报警码与时间戳。
  - 色彩克制：彩色仅用于设备状态、告警/故障标注与核心曲线（正常青绿 `#0F8A64` / `--status-ok`、报警琥珀 `#B4690E` / `--status-warn`、故障工业红 `#C93636` / `--status-fault`、主操作与主曲线钴蓝 `#2563EB` / `--accent`）。

### 1.2 数据流与闭环架构

```mermaid
flowchart LR
    DCMA["dcma 只读遥测库<br/>(4 台设备 · 3s 采样 · 7d 留存)"] --> API1["GET /telemetry/overview<br/>(每台最新 1 行 + 1h 事件计数)"]
    DCMA --> API2["GET /telemetry/sources/{t}/series<br/>+ /events?code_field=all"]
    DCMA --> API3["GET /telemetry/sources/{t}/health<br/>(trend_buckets + event_buckets)"]

    API1 -->|5s 轻轮询| STRIP["全厂 4 设备状态带 + 左轨红/黄徽点"]
    API2 -->|短窗 15m/1h 或事件下钻| CHART["ECharts 双联同步波形<br/>状态带 + markLine + markArea"]
    API3 -->|长窗 6h/24h/7d| TREND["均值/峰谷包络带 + 事件频次分布"]

    CHART <-->|点击事件定位/缩放| FEED["右侧告警与故障事件时间线"]
    FEED -->|一键携带设备+精准时段| WS["/workspace 诊断工作台<br/>新建会话并预填 AI 诊断提问"]
    WS -.->|外链查看实时曲线| STRIP
```

---

## 2. 遥测字段模型与分层展示策略

### 2.1 设备台账（4 台）
沿用 [device_registry.py](file:///d:/Project/Idea/TuAgent/backend/app/services/device_registry.py)：
- `DEV-01` · `1# 变频电机`（`sim_normal`）
- `DEV-02` · `2# 变频电机`（`sim_f07900_blocked`）
- `DEV-03` · `3# 变频电机`（`sim_f30002_overvoltage`）
- `DEV-04` · `4# 变频电机`（`sim_f07011_overtemp`）

### 2.2 31 个字段的展示分层与工程口径

| 层级 | 字段清单 | 单位 / 枚举 | 前端展示规则与注意事项 |
|---|---|---|---|
| **L0 状态与报码** | `status`、`fault_code`、`alarm_code` | `RUNNING`/`STOPPED`/`FAULT`；`"0"` 表示无报码 | 最高优先级：驱动状态带、设备状态徽章、事件时间线、波形 `markLine`/`markArea`。**注意：故障锁存期间物理量可能已回落，需保留触发时刻与锁存区间的双重标注。** |
| **L1 电气与母线** | `dc_voltage`、`current_actual`、`field_current`、`torque_current`、`feedback_power` | `V`、`A`、`A`、`A`、`kW` | `torque_current` 有符号；`feedback_power` 为非负回馈幅值。 |
| **L1 机械与运动** | `speed_setpoint`、`speed_actual`、`torque_setpoint`、`torque_actual`、`actual_power` | `rpm`、`rpm`、`N·m`、`N·m`、`kW` | 设定值用虚线、实际值用实线，直观呈现堵转等背离；`actual_power` 正=电动、负=再生。 |
| **L1 热态与负载** | `motor_temp`、`inverter_temp`、`inverter_radiator_temp`、`air_intake_temp`、`motor_load_rate`、`inverter_load_rate` | `°C`（归一化 `degC` → `°C`）、`%` | **`air_intake_temp == -200` 为无效哨兵值**（后端已按 `valid_value` 转 `null`），前端必须保持 `connectNulls: false`，严禁绘制 `-200`。 |
| **L2 次级工程与常量** | `control_word`、`status_word`、`system_run_time`、`pulse_frequency`（4 kHz）、`motor_power`（0.46 kW） | 位掩码 / `s` / `kHz` / `kW` | **不进入主波形图**；收纳在底部默认折叠的「全量信号实时明细表」中，并对字位与时长做中文解码。 |
| **L3 内部/隐藏字段** | `id`、`timestamp`、`date`、`time`、`create_time`、`device_name`、`inverter_name`、`actual_solution` | 元信息 / 恒 NULL | 仅用于时间轴与底层索引，不作为独立信号列展示；`actual_solution` 始终隐藏。 |

### 2.3 中文信号字典与字位解码（脱敏要求）
- 前端维护统一的中文信号元信息映射表（与 [tool_sanitizer.py](file:///d:/Project/Idea/TuAgent/backend/app/services/tool_sanitizer.py) 中的 `_SIGNAL_LABELS` 口径一致），**禁止将 `GET /metadata` 中含“模拟/仿真/未核实”字样的原始 `description` 直接渲染给用户**。
- 控制字与状态字中文解码口径（用于底部全量明细表）：
  - `control_word`：`5247` → `运行请求 (5247)`、`5246` → `停止请求 (5246)`，其余原样显示十进制与十六进制。
  - `status_word`：先按位检查 `value & 128`（`bit7` 警告标志），基础值 `value & ~128` 映射 `567` → `运行`、`561` → `停止`、`616` → `故障`（如 `695` 解码为 `运行 · 含警告位 (695)`）。
  - `system_run_time`：按 `X 天 Y 小时 Z 分` 格式化，附原始秒数 `title`。

---

## 3. 四维触发条件规范（核心契约）

### 3.1 入口与全局状态感知触发
1. **主动进入**：点击左轨「实时监控」图标或通过 `Ctrl+K` 跳转 `/monitor`；支持 URL 查询参数 `/monitor?device=sim_f30002_overvoltage&window=1h`（非法参数静默回退默认 `1# 变频电机` 与 `1h`）。
2. **左轨状态徽点触发**：用户登录后的任意页面，由轻量 Hook（如 `useTelemetryBadge`）在页面可见时每 **15 秒**（在 `/monitor` 页时直接复用页内 5 秒 `overview` 结果，不重复发请求）检查全厂摘要：
   - 存在任一设备 `active_fault != null`（当前活跃故障）→ 左轨「实时监控」图标右上角亮 **`6px` 工业红点**；
   - 无活跃故障但存在 `active_alarm != null`（当前活跃报警）→ 亮 **`6px` 琥珀黄点**；
   - 全部正常或接口暂不可用 → 不显示徽点（不阻塞其他页面使用）。
3. **从工作台跳转**：在 `/workspace` 的 `SessionContext` 设备胶囊旁，当 `session.default_source` 非空时显示极简图标按钮「查看实时数据」（`aria-label="查看实时数据"`），点击导航至 `/monitor?device=<default_source>`。

### 3.2 告警与报警事件的识别、分级与标注触发
严格复用后端 `_EventScan` 状态机结果（不做前端二次近似），明确 5 种展示触发规则：

| 事件态 | 精确判定条件 | 图表标注与卡片呈现 |
|---|---|---|
| **故障新触发（P0）** | `code_field == "fault_code"` 且 `start_boundary in ("observed_trigger", "code_change")` | 工业红（`#C93636`）**实线 `markLine`** + 顶部红色等宽代码标签（如 `F30002`）+ 红色触发圆点；同时绘制覆盖 `[start_ms, end_ms]` 的淡红 `markArea`（`rgba(201,54,54,0.08)`）。 |
| **报警新触发（P1）** | `code_field == "alarm_code"` 且 `start_boundary in ("observed_trigger", "code_change")` | 琥珀黄（`#B4690E`）**虚线 `markLine`** + 顶部琥珀等宽代码标签（如 `A07910`）；同时绘制覆盖 `[start_ms, end_ms]` 的淡琥珀 `markArea`（`rgba(180,105,14,0.08)`）。 |
| **窗口前延续（边界态）** | `start_boundary == "continued_from_before_window"` | **仅绘制 `markArea` 阴影带，绝不在窗口左边界绘制“新触发竖线”**；事件卡片标注中性灰蓝胶囊 `延续自窗口前`。 |
| **活跃进行中（未清除）** | `end_boundary == "window_open"` | 阴影带延伸至最新采样点；事件卡片标注脉冲胶囊 `活跃中`（故障红 / 报警琥珀）；设备卡顶部同步展示该活跃代码。 |
| **已清除 / 采样断档** | `end_boundary == "observed_clear"` 或 `sampling_gap*` | 明确展示已确认持续时长（换算 `h / min / s`）；若因断档结束则标注 `断档截断`。 |

> **通信在线度判定触发**（基于最新样本距后端读取时刻的延迟 `lag_seconds`）：
> - `lag_seconds <= 15`：`实时在线`（青绿点）；
> - `15 < lag_seconds <= 60`：`采样延迟`（琥珀点，显示延迟秒数）；
> - `lag_seconds > 60` 或无样本：`采集断流`（红/灰点，显式提示最近采样时刻）。

### 3.3 实时轮询与自动暂停触发条件
1. **分层轮询频率**：
   - **全厂设备状态带（`overview`）**：在 `/monitor` 页且页面可见时，请求结束后延时 **5 秒**再次读取；其他页面延时 **15 秒**。P0 精修热缓存目标为 `<150ms`，实测与长尾见验收记录。
   - **选中设备主图与事件（`series + events`）**：仅在 **短窗口（`15m` / `1h`）且 Live 开启**时，请求结束后延时 **6 秒**刷新。使用递归 `setTimeout`，慢请求不被轮询定时器取消；切设备/窗口、隐藏及卸载仍以 `AbortController` 取消过期请求。仅切换信号预设时保留整页数据，只重新请求同一绝对时间窗口的 `/series`，复用 `/health` 与 `/events`。
   - **长窗口（`6h` / `24h` / `7d`）**：默认进入静态历史浏览模式（调 `/health` + `/events`），**不开启 6 秒自动刷图**，仅保留手动刷新按钮与顶部 5 秒设备带。
2. **4 种自动暂停 Live 刷图的触发条件**：
   - 用户切换到长窗口（`6h` / `24h` / `7d`）；
   - 用户手动拖拽 `dataZoom` 缩放，或点击右侧事件卡片进入「事件聚焦/下钻」状态；
   - 浏览器页签切到后台（`document.visibilityState === "hidden"`）；回到前台时若原本为 Live 模式，立即补刷一次并恢复定时；
   - 连续 **3 次**网络/服务端报错 → 自动暂停并展示紧凑错误条与「重新连接」按钮（防止死循环刷接口）。
   - 处于暂停态时，顶栏 Live 胶囊清晰显示 `已暂停 · 点击恢复实时`，点击后重置 `dataZoom` 缩放、退出下钻并立即拉取最新数据。
3. **Live 新事件即时横幅触发**：
   - 在 Live 轮询过程中，前端维护已见事件指纹集合 `Set<"${table}:${code_field}:${code}:${trigger_ms}">`（首次加载初始化集合，不误报历史事件）。
   - 后续轮询若检测到**新增触发事件**，立即在页头下方浮现一条轻量非阻塞通知条（可关闭，最多展示最新 1 条 + 其余计数）：
     - 文案示例：`3# 变频电机 刚刚触发故障 F30002（21:40:09）` + 两个微按钮 `[定位波形]` `[AI 诊断]`。

### 3.4 与诊断工作台的双向联动触发（核心闭环）
在监控页点击任意**事件卡片的「AI 诊断」**或**设备顶栏的「AI 诊断」**时：
1. 调用 `sessionsApi.create({ default_source: tableName, title: ... })` 创建新诊断会话（或由 `/workspace` 路由 state 接管创建，确保单次点击防重复）。
2. 导航至 `/workspace?session=<new_session_id>`，通过 React Router `location.state` 传入 `prefillPrompt`（与可选 `autoFocus: true`）：
   - **事件触发的预填文案**（使用设备显示名与精确北京时间，绝不暴露 `sim_*`）：
     `分析 3# 变频电机在 2026-12-01 21:40:09 触发的 F30002 故障（持续约 1m 18s），结合触发前后 10 分钟的关键运行参数波动与设备手册，给出故障原因与排查步骤。`
   - **设备级触发的预填文案**：
     `检查 3# 变频电机最近 1 小时的运行状态、关键参数波动及故障报警情况。`
3. `/workspace` 的 `ActiveConversation` 接收 `prefillPrompt` 后自动填入输入框并聚焦（**不自动擅自提交消耗 Token**，让工程师可按需微调后回车发送；同时消费后清理 `location.state`，避免刷新页面重复填充）。

---

## 4. 后端增量 API 契约（`backend/`）

保持现有 `/sources`、`/metadata`、`/series`、`/events`、`/health` 完全向下兼容，新增/增强 **2 处轻量只读能力**：

### 4.1 新增 `GET /api/v1/telemetry/overview`
- **权限**：`CurrentUser`（登录即可）。
- **查询参数**：可选 `summary_window_seconds: int = 3600`（范围 `300..86400`，默认 `3600`，用于统计近 1h 故障/报警次数）。
- **实现要求（低延迟核心）**：
  1. **最新快照部分（不缓存，每次实时点查）**：在单个只读事务内对 4 张表各调用一次 `samples(table, SNAPSHOT_FIELDS, now - RETENTION_MS, now + 60_000, limit=1, newest_first=True)`。MySQL 读取器从末端 60 秒开始向后扩窗，空窗时扩大范围，保留数值时间戳/id 倒序 `LIMIT 1` 的精确语义；利用现有时间索引，避免每次排序七天数据。元数据复用 600 秒缓存，冷读复用当前快照事务。延迟实测见验收记录。
  2. **窗口事件计数部分（短 TTL 缓存 15s）**：按 `(source_instance, summary_window_seconds)` 缓存 4 台设备的近 1h 故障/报警新触发次数与最近触发摘要（失败不缓存，避免每次 5s 轮询都扫 4 张表的 1 小时数据！）。
  3. 数值严格经过 `valid_value()` 过滤（如 `air_intake_temp == -200` → `null`）与 `scale_factor / offset_value` 换算。
- **响应结构**：
```json
{
  "read_at_ms": 1796132875000,
  "read_at_beijing": "2026-12-01T21:47:55.000+08:00",
  "summary_window_seconds": 3600,
  "items": [
    {
      "table_name": "sim_f30002_overvoltage",
      "device_id": "DEV-03",
      "display_name": "3# 变频电机",
      "model_series": "SINAMICS G120",
      "online_status": "online",
      "lag_seconds": 4.8,
      "latest_timestamp_ms": 1796132871000,
      "latest_time_beijing": "2026-12-01T21:47:51.000+08:00",
      "status": "RUNNING",
      "fault_code": "0",
      "alarm_code": "0",
      "active_fault": null,
      "active_alarm": null,
      "signals": {
        "dc_voltage": 556.24,
        "speed_actual": 977.63,
        "current_actual": 1.06,
        "torque_actual": 0.23,
        "motor_temp": 41.11,
        "inverter_temp": 38.2,
        "air_intake_temp": 24.9,
        "motor_load_rate": 57.74,
        "inverter_load_rate": 45.94,
        "actual_power": 0.02,
        "feedback_power": 0.0,
        "speed_setpoint": 980.0,
        "torque_setpoint": 0.23,
        "field_current": 1.05,
        "torque_current": 0.14,
        "inverter_radiator_temp": 38.5,
        "pulse_frequency": 4.0,
        "motor_power": 0.46,
        "control_word": "5247",
        "status_word": "567",
        "system_run_time": 612480
      },
      "recent_summary": {
        "fault_trigger_count": 2,
        "alarm_trigger_count": 0,
        "latest_fault": {
          "code": "F30002",
          "timestamp_ms": 1796132409000,
          "time_beijing": "2026-12-01T21:40:09.000+08:00"
        },
        "latest_alarm": null
      }
    }
  ]
}
```
> 说明：`online_status` 取值为 `"online"`（`<= 15s`）、`"delayed"`（`15s..60s`）、`"offline"`（`> 60s` 或无数据）；`active_fault` / `active_alarm` 为当前最新行的非 `"0"` 代码（否则 `null`）。`signals` 同时满足顶部 4 卡核心数字与底部「全量信号实时明细表」的实时列需求，一举两得！

### 4.2 增强 `GET /api/v1/telemetry/sources/{table_name}/events`
- 将查询参数 `code_field` 扩展为 `Literal["fault_code", "alarm_code", "all"]`（默认仍为 `"fault_code"`，完全兼容既有调用与单测）。
- 当 `code_field == "all"` 时：
  - **一次只读扫表**同时读取 `("fault_code", "alarm_code")` 及其前驱，分别喂给两个 `_EventScan` 状态机（与 `health.py` 同策略），将 1 小时窗口扫描耗时直接减半。
  - 响应返回：
    ```json
    {
      "table_name": "sim_f07011_overtemp",
      "profile_version": "g120_sim_v1",
      "code_field": "all",
      "requested_range": { "start_ms": ..., "end_ms": ..., "start_beijing": "...", "end_beijing": "..." },
      "fault_events": { "event_count": 1, "new_trigger_count": 1, "events": [...], "events_truncated": false },
      "alarm_events": { "event_count": 1, "new_trigger_count": 1, "events": [...], "events_truncated": false },
      "events": [
        { "code_field": "fault_code", "code": "F07011", "...": "按触发/首见时间倒序合并后的完整事件列表" }
      ],
      "events_truncated": false
    }
    ```
- **长窗安全保障**：若 `last_seconds > 86400`（如 `7d`）导致 `SampleWindow` 超行或耗时偏大，前端在 `7d` 模式下**仅依赖 `/health` 返回的 `event_buckets` + `fault_summary` + `alarm_summary`**，不盲目调用全量 7 天 `/events`；用户点击某个有事件的 `event_buckets` 柱条时，再按该桶的 `[start_ms, start_ms + bucket_seconds*1000]` 按需拉取 `/events?code_field=all` 与局部高清 `/series` 下钻！

---

## 5. 前端页面架构与组件设计（`frontend/`）

### 5.1 新增与改动文件规划
- **路由与壳层**：
  - `frontend/src/main.tsx`：新增懒加载路由 `/monitor` → `MonitorPage`。
  - `frontend/src/components/AppLayout.tsx`：左侧导航新增 `实时监控`（图标推荐 Lucide `Gauge` 或 `LineChart`，带红/黄活跃事件徽点），同步加入 `CommandPalette` 导航项。
  - `frontend/src/components/SessionContext.tsx`：选中具体设备时在胶囊旁补充轻图标外链「查看实时数据」。
  - `frontend/src/pages/WorkspacePage.tsx`：支持读取 `location.state.prefillPrompt` 自动填充并聚焦输入框（消费后清除 state）。
- **API 与纯逻辑模块（强单测覆盖）**：
  - `frontend/src/api/telemetry.ts` & `types.ts`：补充 `overview()`、`events(table, window, codeField)` 与对应 TS 类型。
  - `frontend/src/lib/telemetrySignals.ts`：中文信号字典、单位归一化（`degC` → `°C`）、4 组场景预设（`core` / `electrical` / `motion` / `thermal`）、控制字/状态字解码、时长与延迟格式化。
  - `frontend/src/lib/monitorChart.ts`：纯函数生成 ECharts Option（短窗双联同步曲线 + 状态条 + `markLine`/`markArea`；长窗 `trend_buckets` 均值+min/max 包络带 + `event_buckets` 柱图），方便 Vitest 完整单测。
- **核心 UI 组件**：
  - `frontend/src/pages/MonitorPage.tsx`：主页面（四层布局、URL 参数同步、Live/暂停状态机、新事件横幅、下钻返回、AI 诊断跳转）。
  - `frontend/src/components/MonitorDeviceStrip.tsx`：第一层 4 台设备紧凑切换卡。
  - `frontend/src/components/MonitorEventFeed.tsx`：右侧告警与故障事件时间线（筛选、状态标签、定位波形、AI 诊断按钮）。
  - `frontend/src/components/MonitorSignalTable.tsx`：第四层可折叠全量信号与控制/状态字明细表。

### 5.2 四层界面与交互细节

#### 第一层：紧凑顶栏（`56px`）+ 全厂 4 设备状态带
- **顶栏**：
  - 左：标题 `实时监控` + Live 状态胶囊（在线绿点脉冲 `实时 · 3s` / 暂停灰点 `已暂停 · 恢复实时` + 最新采样时间 `HH:MM:SS`）。
  - 右：时间窗分段选择器（`15m` | `1h` | `6h` | `24h` | `7d`）+ 手动刷新按钮 + 「AI 诊断」轻量按钮。
- **4 设备状态卡（4 列网格，`<=1050px` 变 2 列，`<=600px` 变 1 列）**：
  - 左侧 `3px` 语义色条：当前有活跃故障 → 红；当前有活跃报警 → 琥珀；正常但近 1h 有事件 → 浅琥珀/红；全正常 → 透明。
  - 信息密度严格克制（2 行）：
    - 第 1 行：设备名（`3# 变频电机`）+ 状态胶囊（`运行中` / `停机` / `故障 F30002` / `报警 A07910` / `断流`）。
    - 第 2 行：3 项高频实时值（`556.2 V · 978 rpm · 41.1 °C`，`tabular-nums`）+ 近 1h 事件微标（如 `2 故障` / `1 报警`，0 次时不占视觉噪点）。

#### 第二层：当前设备 5 格 KPI 摘要条
聚焦选中设备，单行 5 枚紧凑卡片（纯白卡 + `1px` 细边，拒绝仪表盘指针图）：
1. **运行状态 & 可用率**：当前态 + 本窗运行占比（如 `96.2%`）+ 顶部/底部 `4px` 三色占比进度条（绿 `RUNNING` / 灰 `STOPPED` / 红 `FAULT`）。
2. **直流母线电压**：实时 `V` + 副标 `均 / 峰`（来自 `/health` 的 `signal_stats`）。
3. **实际转速 & 电流**：实时 `rpm` + 副标 `电流 A · 负载率 %`。
4. **电机温度**：实时 `°C` + 副标 `变频器 °C · 进风 °C`（`-200` 缺测显示 `—`）。
5. **故障与报警态势**：本窗故障次数 / 报警次数 + 最新触发码与相对时间（如 `F30002 · 7 分钟前`）。

#### 第三层：7:3 主监控区（波形图 + 告警/故障时间线）
- **左侧主图卡（~70%）**：
  - **顶栏**：左侧 5 枚分段/预设标签（`综合核心` | `电气母线` | `速度转矩` | `热态负载` | `自定义` Popover，自定义按分组选择 1～6 项，单项显示单子图）；浮层分组内双列、复选框横排、最大高度 `min(420px, 70vh)` 可滚动。右侧在下钻模式下显示面包屑提示条（如 `正在查看 F30002 触发前后 15 分钟高清波形 · [返回 7 天总览]`）。双/三联图仅最底部显示 X 轴时间刻度；事件代码仅首图顶部显示水平浅底圆角徽章，其余子图保留对齐标线及阴影。
  - **短窗模式（`15m` / `1h` 及事件下钻）**：
    - 顶部贴合一条 `10px` 高度的 **运行状态色带**（按采样点 `status` 连续段着色：绿 `RUNNING` / 浅灰 `STOPPED` / 红 `FAULT`）。
    - 下方为 **ECharts 双联同步子图**（共享时间 X 轴 + `axisPointer.link` 联动十字准星 + 底部细 `dataZoom` 滑块）：
      - `综合核心`：上图 `dc_voltage (V)` 左轴 + `speed_actual (rpm)` 右轴；下图 `current_actual (A)` 左轴 + `motor_temp (°C)` 右轴。
      - `电气母线`：上图 `dc_voltage (V)` + `feedback_power (kW)`；下图 `current_actual (A)` + `torque_current (A)` + `field_current (A)`。
      - `速度转矩`：上图 `speed_setpoint`（虚线）vs `speed_actual`（实线）；下图 `torque_setpoint`（虚线）vs `torque_actual`（实线）+ `actual_power (kW)`。
      - `热态负载`：上图 4 路温度（`motor_temp`、`inverter_temp`、`inverter_radiator_temp`、`air_intake_temp`）；下图 2 路负载率（`motor_load_rate`、`inverter_load_rate`）。
    - **事件叠加标注**：两张同步子图均叠加故障红实线 + 淡红锁存带、报警琥珀虚线 + 淡琥珀带；`Tooltip` 顶部若该时间点处于故障/报警区间，以红/琥珀徽章置顶列出当前激活代码，随后展示等宽对齐的物理量数值与单位。
    - Y 轴默认 `scale: true`，断档与无效值 `connectNulls: false` 留白不连线。
  - **长窗模式（`6h` / `24h` / `7d`）**：
    - 消费 `/health` 返回的 `trend_buckets` + `event_buckets`：
      - 上区：核心趋势折线（实线 `mean` + 极浅半透明 `min..max` 峰谷包络带），悬浮显示该桶均值、峰值与谷值；
      - 下区：紧凑事件频次柱图（故障红柱 + 报警琥珀柱），**点击任一有事件的柱条即可一键下钻**到该时段的高清 `/series` + `/events` 波形！
- **右侧事件时间线卡（~30%，最小 `320px`，`<=1100px` 折行至主图下方）**：
  - 顶部分段筛选：`全部` | `故障` | `报警`。
  - 事件卡片按时间倒序排列：
    - 顶部：色点 + 等宽代码（`F30002` / `A07910`）+ 状态胶囊（`活跃中` / `已清除` / `延续自窗口前`）。
    - 中部：触发时刻（北京时间精确到秒）+ 持续时长（自动格式化）。
    - 底部：两个紧凑操作：`定位波形`（未降采样短窗直接 `dataZoom` 聚焦至 `[trigger - 120s, end + 120s]`；已降采样短窗重新读取该范围，使用 `max_points=2000` 保留局部 3 秒点并提供返回原窗口入口；长窗直接进入该事件前后 15 分钟高清下钻）与 `AI 诊断`。
  - 空态：无故障无报警时以克制的青绿勾选空态展示「本时段设备运行平稳，无故障与报警触发」。

#### 第四层：底部可折叠「全量信号实时明细表」
- 默认收起，展开按钮标注「展开全量运行参数与控制/状态字（21 项）」。
- 展开后按「电气 / 机械 / 热态与负载 / 控制与状态字」分组展示精密表格（复用冷白表头与 `tabular-nums`）：中文名、字段代码、当前实时值、窗口均值/峰谷（有则展示）、单位。

---

## 6. 性能与质量验证门槛

1. **后端接口响应**：
   - `GET /api/v1/telemetry/overview`（4 台设备最新快照 + 缓存计数）：本机数据库目标 `< 100ms`；
   - `GET /api/v1/telemetry/sources/{t}/events?code_field=all`（1h 窗）：单次扫表，比拆两次请求耗时减半；
   - 7d 窗切换不触发全表 20 万行明细扫描，直接走单次扫表的 `/health`。
2. **ECharts 渲染稳定**：
   - 新增 `MarkAreaComponent` 与 `AxisPointerComponent` 注册至 `Chart.tsx`（保持 `Chart` 实例不随轮询重建，增量 `setOption`，并支持外部受控 `dataZoom` 聚焦或事件点击回调）。
3. **测试覆盖**：
   - 后端 `pytest` 覆盖 `overview` 权限/脱敏/无效值过滤/在线态判定/缓存失效，以及 `events?code_field=all` 合并去重与边界状态；
   - 前端 `Vitest` 覆盖 `telemetrySignals` 解码、`monitorChart` 配置生成（含 `markLine`/`markArea`/`connectNulls: false`/空值与包络带）、Live 轮询与 4 种自动暂停触发、新事件横幅去重、一键 AI 诊断路由状态传递；
   - Playwright 模拟 E2E 覆盖 `1280×800` 桌面与 `390×844` 移动断点，验证无横向溢出、设备切换、时间窗切换、点击事件聚焦与跳转工作台预填。

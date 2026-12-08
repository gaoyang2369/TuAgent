# TuAgent v3.2 实时监控与告警可视化面板实施计划

> **关联技术规范**：[TuAgent 实时监控与告警可视化面板技术规范](../architecture/realtime-monitor-spec.md)
>
> **关联决策记录**：[ADR-010](../product/product-decisions.md#adr-010v32-实时监控与告警可视化面板--独立监控页四维触发条件分层波形下钻与工作台双向联动)
>
> **拆阶段原则**：拆分为 **Stage H（后端轻量只读遥测聚合接口）** 与 **Stage I（前端 `/monitor` 实时监控页、双联波形、事件标注与工作台双向联动）** 共 2 个独立可验证、可回滚的原子阶段。严禁破坏 `src/tuagent/` 核心 SDK 契约与 `dcma` 只读红线。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage H** | 新增轻量全厂快照接口 `GET /api/v1/telemetry/overview` 与合并事件查询 `events?code_field=all`，保障 5s 轮询低延迟与单次扫表 | `backend/app/services/telemetry_service.py`、`backend/app/api/v1/telemetry.py`、`backend/tests/`、`docs/architecture/api-contract.md` | ✅ 已完成，见 [Stage H 验收](../evidence/v3.2-realtime-monitor/realtime-monitor-stage-h-verification.md) |
| **Stage I** | 落地独立 `/monitor` 实时监控页、4 设备状态带、KPI 摘要、ECharts 双联同步波形 + 故障/报警 `markLine`/`markArea` 标注、长窗包络下钻、Live 自动暂停与 `/workspace` 双向联动 | `frontend/src/api/telemetry.ts`、`types.ts`、`lib/telemetrySignals.ts`、`lib/monitorChart.ts`、`components/Chart.tsx`、`AppLayout.tsx`、`SessionContext.tsx`、`Monitor*.tsx`、`pages/MonitorPage.tsx`、`WorkspacePage.tsx`、`main.tsx`、`styles.css`、`frontend/e2e/` | ✅ 已完成，见 [Stage I 验收](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md) |

---

## Stage H：后端轻量遥测聚合与合并事件接口（`backend/`）

### H.1 目标
1. 提供毫秒级全厂 4 设备实时快照接口 `GET /api/v1/telemetry/overview`，支撑顶部设备状态带 5s 轮询与左轨活跃故障/报警红黄徽点，避免 4 台并发重扫。
2. 扩展 `GET /api/v1/telemetry/sources/{table_name}/events` 支持 `code_field=all`，在一次只读扫表内同时完成 `fault_code` 与 `alarm_code` 状态机扫描，完整输出触发/清除/持续时长与边界态。

### H.2 任务拆解
- [x] **实现全厂快照与短 TTL 摘要缓存**（`backend/app/services/telemetry_service.py`）：
  - 在单个只读上下文内对 4 台设备各读取 `limit=1, newest_first=True` 的最新 1 行快照（含 `status`、`fault_code`、`alarm_code`、全部 18 个数值信号、`control_word`、`status_word`、`system_run_time`）。
  - 对每个数值字段应用 `valid_value()`（确保 `air_intake_temp == -200` 转为 `null`）及 `scale_factor`/`offset_value` 换算；输出 `lag_seconds` 与 `online_status`（`online <= 15s` / `delayed <= 60s` / `offline > 60s` 或无样本），提取 `active_fault` / `active_alarm`。
  - 增加线程安全的短 TTL 缓存（默认 `15s`，按 `(source_instance, summary_window_seconds)` 隔离，失败不缓存，返回副本）用于缓存各设备近 `summary_window_seconds` 的 `fault_trigger_count`、`alarm_trigger_count`、`latest_fault`、`latest_alarm`；支持通过参数覆盖窗口（`300..86400`，默认 `3600`）。
- [x] **实现 `events?code_field=all` 单次扫表合并扫描**（`backend/app/services/telemetry_service.py`、`backend/app/api/v1/telemetry.py`）：
  - 保留 `code_field="fault_code"` 与 `"alarm_code"` 既有响应结构 100% 兼容。
  - 当 `code_field == "all"` 时，单次 `SampleWindow` 读取 `("fault_code", "alarm_code")` 并分别运行 `_EventScan`（复用 `find_events` 语义），返回 `fault_events`、`alarm_events` 及合并后按触发/首见时间倒序的 `events`（每项带 `code_field`）。
  - 注意：`target_code` 仅在单字段模式或按精确码筛选时生效，非法参数返回 `400 VALIDATION_ERROR`。
- [x] **注册路由与统一鉴权**（`backend/app/api/v1/telemetry.py`）：
  - 挂载 `GET /api/v1/telemetry/overview`（带 `CurrentUser` 鉴权，遥测连接异常统一返回 `503 TELEMETRY_UNAVAILABLE`）。
  - 保持不暴露“模拟/仿真”字样，设备标识统一来自 `device_registry.DEVICES`。
- [x] **补充后端自动化测试**（`backend/tests/`）：
  - 覆盖 `overview` 鉴权（未登录 401）、4 设备脱敏显示名、`-200` 哨兵置 `null`、`online`/`delayed`/`offline` 三态判定、活跃故障/报警识别、15s 摘要缓存命中与失败不缓存；
  - 覆盖 `events?code_field=all` 同时捕获 `F07011` 与 `A07910`、`continued_from_before_window` 与 `window_open` 边界态、倒序合并及单字段向后兼容；
  - 确认核心 SDK 145 项测试与既有后端 81 项测试零回归（规划中的 78 项为终期收尾前数量）；本阶段新增 33 项，后端合计 114 项通过。

### H.3 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 全部测试与 Lint 退出 0；无新增 Python 依赖；无数据库表结构修改；无对 `dcma` 的写操作。
- 将验证记录写入 `docs/evidence/v3.2-realtime-monitor/realtime-monitor-stage-h-verification.md`，勾选本阶段任务，更新 `docs/progress/current-status.md`，执行原子本地 `git commit`（不 `git push`）。

2026-12-01 验收：核心 145 项、后端 114 项与两端 Ruff 全部退出 0。已用离线调用计数验证四台设备同一事务点查、15 秒缓存与单次双字段范围扫描；未执行真实 `dcma` 延迟基准，`<100ms` 目标留待真实环境实测。详见 [Stage H 验证记录](../evidence/v3.2-realtime-monitor/realtime-monitor-stage-h-verification.md)。

---

## Stage I：前端实时监控面板与工作台双向联动（`frontend/`）

### I.1 目标
1. 按照冷白精密工业风落地独立一级页面 `/monitor`，实现 4 设备实时总览、5 格 KPI 摘要、ECharts 双联同步波形（含状态色带、故障红线/锁存阴影带、报警琥珀虚线/阴影带）、长窗包络与点击下钻、右侧告警时间线双向定位与底部折叠全量参数表。
2. 落地四维触发条件：左轨活跃故障/报警红黄徽点、Live 轮询与 4 种自动暂停条件、新事件即时通知条、以及监控页 ↔ `/workspace` 双向一键联动。

### I.2 任务拆解
- [x] **扩展 API 客户端与信号/图表纯函数层**：
  - 更新 `frontend/src/api/types.ts` 与 `frontend/src/api/telemetry.ts`，接入 `overview()` 与 `events(table, window, codeField)`。
  - 新建 `frontend/src/lib/telemetrySignals.ts`：完整脱敏中文信号字典、单位归一化（`degC` → `°C`）、4 组场景预设（`综合核心`、`电气母线`、`速度转矩`、`热态负载`）、`control_word`/`status_word` 中文位解码、时长与相对时间格式化。
  - 新建 `frontend/src/lib/monitorChart.ts`：
    - 短窗 ECharts 配置：顶部运行状态色带 + 上下双联同步子图（`axisPointer.link`、`scale: true`、`connectNulls: false`、`dataZoom` 滑块）+ 故障/报警 `markLine`（仅新触发/跳码）与 `markArea`（含窗口前延续与进行中）+ 置顶激活码的精密 Tooltip；
    - 长窗 ECharts 配置：`trend_buckets` 均值线 + `min..max` 峰谷包络带 + `event_buckets` 故障/报警频次柱图。
- [x] **升级 `Chart.tsx` 支撑 `markArea`、缩放回调与柱图点击下钻**：
  - 注册 `MarkAreaComponent`、`AxisPointerComponent`（如有需要）；支持可选 `onDataZoom`、`onChartClick` 与受控 `zoomRange` 同步（供右侧点击事件卡定位波形时调用），保持既有 `ReportChart` 100% 兼容且不随数据刷新销毁重建实例。
- [x] **构建 `/monitor` 页面与核心子组件**：
  - `MonitorDeviceStrip.tsx`：4 设备紧凑状态卡（语义左色条、实时值、近 1h 故障/报警微标、点击切换）。
  - `MonitorEventFeed.tsx`：右侧事件时间线（`全部`/`故障`/`报警` 筛选、`活跃中`/`已清除`/`延续自窗口前` 胶囊、`定位波形` 与 `AI 诊断` 按钮、平稳运行空态）。
  - `MonitorSignalTable.tsx`：底部默认折叠的全量信号实时快照与控制/状态字解码表。
  - `MonitorPage.tsx`：四层响应式布局、URL 参数联动、5s `overview` + 6s 短窗 Live 轮询、4 种自动暂停触发（长窗 / 缩放或聚焦 / 页面隐藏 / 连续 3 次报错退避）、Live 新事件横幅去重、长窗点击柱条或事件一键下钻高清波形与返回。
- [x] **接入导航轨、全局红黄徽点与工作台双向联动**：
  - `main.tsx` 注册 `/monitor` 懒加载路由；
  - `AppLayout.tsx` 左轨新增 `实时监控` 入口（含后台 15s 轻检测活跃故障/报警红黄 `6px` 徽点，在 `/monitor` 页时避免重复轮询），同步接入 `CommandPalette`；
  - `SessionContext.tsx` 选中设备时新增「查看实时数据」轻外链跳转 `/monitor?device=...`；
  - `WorkspacePage.tsx` 支持消费 `location.state.prefillPrompt` 自动预填并聚焦输入框（不擅自自动发送，消费后清空 state）。
  - 完善 `styles.css` 冷白精密样式与桌面 `1280px` / 平板 `1050px` / 移动 `700px & 390px` 响应式规则，确保零横向溢出。
- [x] **补充单元测试与模拟 E2E 验收**：
  - Vitest 覆盖：`telemetrySignals` 解码与格式化、`monitorChart` 短窗双联/边界 `markLine`/`markArea`/`connectNulls: false` 与长窗包络带、`MonitorPage` 轮询/暂停/下钻/新事件横幅/AI 诊断跳转、`AppLayout` 红黄徽点与 `WorkspacePage` 预填消费；
  - Playwright 模拟 E2E 覆盖 `/monitor` 桌面 `1280×800` 与移动 `390×844` 完整交互流程并核验截图（零横向溢出、曲线与故障/报警红黄标注清晰可读）。

### I.3 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
cd ..\frontend
npm run typecheck
npm run lint
npm test
npm run build
npm run test:e2e -- --grep-invert "real FastAPI"
```
- 全仓三端单测、Ruff、TypeScript、ESLint、生产构建与模拟 E2E 全部通过；无新增 npm/Python 依赖。
- 将验证证据写入 `docs/evidence/v3.2-realtime-monitor/realtime-monitor-verification.md`，勾选本计划全部完成项，更新 `docs/progress/current-status.md`，执行原子本地 `git commit`（不 `git push`）。

2026-12-01 验收：核心 145、后端 114、前端 187 项单测与 22 项模拟 E2E 全通过，所有指定验证命令退出 0；桌面、移动与长窗截图已核验，1280 / 1050 / 700 / 390px 无横向溢出。仅修改前端与相关文档，零新增依赖。详见 [Stage I 验证记录](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md)。

## P0/P1 实机精修（2026-12-01）

- [x] SDK 同位数正整数窗口追加现有索引范围，保留精确过滤、前导零和重复时间戳排序；最新单点向后扩窗，overview 复用元数据缓存。
- [x] 5/6/15 秒轮询改为请求结束后计时，保留隐藏/切换/卸载取消；预设仅重读 series 且不清屏。
- [x] 自定义浮层横排双列可滚动，允许 1～6 项；单图/双图/三图仅底部时间轴，首图代码水平徽章。
- [x] 已降采样短窗事件进入前后 120 秒高清下钻；时长单位与设备编号细节修正。
- [x] 全仓 147 / 115 / 191 项单测、24 项模拟 E2E 和全部质量检查退出 0；刷新并检查五张截图。
- [x] 真实 dcma 只读基准：热 overview 10 次最大 96.00ms；四设备 1h all_events 中位数 83.31～91.66ms，现有时间索引命中 range。
- [ ] 性能长尾复验：all_events 40 次中 5 次超过 100ms，最大 5368.70ms（连接/事务启动 5336.46ms），尚未实现逐次 <100ms。

实现、样本、限制及截图见 [精修验收记录](../evidence/v3.2-realtime-monitor/realtime-monitor-verification.md#6-p0p1-精修与真实-dcma-基准2026-12-01)。未改依赖、数据库结构或写入 dcma。

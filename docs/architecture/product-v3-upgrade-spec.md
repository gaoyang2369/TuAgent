# TuAgent v3 产品体验与核心流程重构技术规范

> **状态**：已确认（产品决策见 [ADR-008](../product/product-decisions.md#adr-008v3-产品化升级--思考过程分流规划面板自动显隐运行报告模板化与交互图表输入区瘦身及设备抽象)）
>
> **目标范围**：跨 `src/tuagent/`（核心 Agent 与遥测）、`backend/`（FastAPI 服务与 SSE 桥接）、`frontend/`（React 诊断工作台与图表渲染）全栈协同改造。
>
> **工程红线（遵循 `AGENTS.md`）**：
> - `src/tuagent/` **严禁反向依赖** `backend/` 或 `frontend/`，且根 `pyproject.toml` 基础依赖保持精简。
> - 遥测库 `dcma` 为**严格只读数据源**，禁止写入业务表。
> - `backend/` 所有会话、消息、报告、Trace 与私有手册读写必须保持 `user_id == current_user.id` 强隔离。
> - 既有数据库表结构与历史会话数据保持向前兼容（本次改造**无需破坏性 DDL 变更**，保留既有字段兼容性）。

---

## 1. 总体数据流与界面职责划分

```mermaid
flowchart LR
    U["用户提问<br/>（仅 1 枚目标设备胶囊，或自然语言指定）"] --> API["FastAPI POST /api/v1/sessions/{id}/runs"]
    API --> AG["TuAgent Core<br/>(北京时间 + 设备台账 + 智能默认窗 + update_plan)"]
    AG -->|update_plan & 工具调用| SSE1["SSE: plan_update / tool_start / tool_end / turn_start"]
    AG -->|最终非工具轮次| SSE2["SSE: text_delta<br/>(6 章节中文 Markdown + ```chart``` 块)"]
    SSE1 --> RP["右侧「分析规划与进度」面板<br/>思考时自动展开 · 回答完延迟 1s 自动收起"]
    SSE2 --> CP["中央主对话流<br/>纯净最终回答 + 交互式 ECharts 图表 + 一键复制/导出"]
    CP -->|点击手册页码引用| PDF["按需 PDF 原文溯源弹窗"]
```

---

## 2. 核心 SDK 改造规范（`src/tuagent/`）

### 2.1 新增任务规划工具 `update_plan`
- **文件路径**：新建 `src/tuagent/diagnosis/plan.py`，并在 `src/tuagent/diagnosis/runner.py` 的 `build_diagnosis_agent()` 中注册。
- **Pydantic 参数契约**：
  ```python
  class PlanStep(BaseModel):
      model_config = ConfigDict(extra="forbid")
      id: str = Field(min_length=1, max_length=32)
      title: str = Field(min_length=1, max_length=64, description="简明中文步骤标题（4~16字）")
      status: Literal["pending", "in_progress", "done", "skipped", "failed"]
      detail: str | None = Field(default=None, max_length=200, description="可选一句话进展或阶段结论")

  class PlanArgs(BaseModel):
      model_config = ConfigDict(extra="forbid")
      goal: str = Field(min_length=1, max_length=160, description="一句话任务目标")
      steps: list[PlanStep] = Field(min_length=1, max_length=8)
  ```
- **执行与返回**：
  - `read_only=False`（串行执行，避免同批次多步状态乱序覆盖）。
  - 返回 `ToolOutput(json.dumps({"status": "ok", "goal": args.goal, "steps": [...]}, ensure_ascii=False), details={"status": "ok", "goal": args.goal, "steps": [...]})`。
  - 纯内存回执，不写磁盘、不依赖任何 Web 框架。

### 2.2 `summarize_device_health` 单次扫表合并与图表聚合桶
- **文件路径**：`src/tuagent/telemetry/health.py`。
- **问题根因**：当前 `_operating_stats()` 扫描一次全窗，`find_events(fault_code)` 与 `find_events(alarm_code)` 各再扫描全窗与前驱，单次调用合计 3 次全窗扫表 + 2 次前驱查询，7 天窗扫描约 60 万行。
- **合并设计**：
  1. 在一次 `db.samples(table, ("status", "fault_code", "alarm_code", *signals), available_start, available_end)` 流式遍历中，同步完成：
     - `status_breakdown`（保持原有口径：仅计相邻 3000ms 同状态连续段）；
     - `signal_stats`（保持原有 `min` / `max` / `mean` / `latest` 与 `ref` 口径）；
     - `fault_code` 与 `alarm_code` 事件状态机（只需窗口起点前至多 2 条前驱查询即可判断首样本是否延续，无需再重扫窗口主体！保留原有 `new_trigger_count`、`by_code`、`latest_confirmed_trigger`、`active_at_window_end` 精确口径，**确保 `tests/test_health_summary.py` 全部既有断言 100% 通过**）。
  2. **新增轻量聚合桶字段 `trend_buckets` 与 `event_buckets`**：
     - 自动按窗口跨度选取桶宽，控制桶数在 `12..32` 之间：
       - `<= 2 小时`：`300s`（5 分钟）
       - `<= 12 小时`：`1800s`（30 分钟）
       - `<= 36 小时`：`3600s`（1 小时）
       - `<= 4 天`：`10800s`（3 小时）
       - `<= 7 天`：`21600s`（6 小时）
     - `trend_buckets`（数组）：
       ```json
       {
         "bucket_seconds": 21600,
         "labels": ["11-24 18:00", "11-25 00:00"],
         "start_ms": [1795514400000, 1795536000000],
         "signals": {
           "dc_voltage": { "unit": "V", "mean": [562.4, 561.8], "max": [800.0, 800.0], "min": [556.5, 556.8] },
           "speed_actual": { "unit": "rpm", "mean": [1201.2, 1198.4], "max": [1400.0, 1400.0] },
           "motor_temp": { "unit": "degC", "mean": [42.1, 41.9], "max": [43.5, 43.2] },
           "current_actual": { "unit": "A", "mean": [18.4, 18.2], "max": [24.1, 23.9] }
         }
       }
       ```
       （数值保留至多 2 位小数以压缩 Token；`_bounded_content()` 超出 16 KB 上限时优先保留 `status_breakdown`、`fault_summary`、`alarm_summary`、`signal_stats`，按需缩减 `trend_buckets` 信号数。）
     - `event_buckets`（数组）：按与 `trend_buckets` 对齐的桶或自然日桶统计每个桶内的 `fault_triggers` 与 `alarm_triggers` 计数，供故障分布柱状图直接消费。

### 2.3 `submit_diagnosis_record` 校验修复与体验优化
- **文件路径**：`src/tuagent/diagnosis/record.py`。
- **必改项**：
  1. **补齐 `mean` 索引 Bug**：`_Evidence.collect` 处理 `summarize_device_health` 时，将 `for metric in ("min", "max", "latest"):` 扩展为同时索引 `mean`（使用该信号或窗口 ref 兼容校验，不再因引用 `mean` 必然报 `evidence_mismatch`）。
  2. **无害时间格式归一化**：`_matches("time_beijing", claimed, observed)` 除精确字符串相等外，若两者均可解析为带 `+08:00`（或缺省按 `+08:00` 解释）的 ISO 时间且换算至秒/毫秒精度一致（允许省略 `.000` 或空格替代 `T`），即判为匹配。
  3. **合理数值容差**：对 `mean` / `rate_per_second` 等派生浮点指标，容差放宽为 `abs(claimed - observed) <= max(1e-2, abs(observed) * 1e-3)`；对原始点精确值保持 `1e-4`。
  4. 保持既有 `tests/test_diagnosis_record.py` 全部负面校验用例（如编造 ref、篡改页码、伪造 quote、编造明显错误数值）依然严格拦截！

### 2.4 `build_diagnosis_agent` 上下文增强与 Skills 重构
- **文件路径**：
  - `src/tuagent/diagnosis/runner.py`
  - `src/tuagent/diagnosis/skills/operational-report/SKILL.md`
  - `src/tuagent/diagnosis/skills/fault-diagnosis/SKILL.md`
  - `src/tuagent/diagnosis/skills/telemetry-analysis/SKILL.md`
  - `src/tuagent/diagnosis/skills/diagnostic-report/SKILL.md`
- **`build_diagnosis_agent` 新增可选参数**（全部带默认 `None`，保持现有调用方与测试 100% 兼容）：
  - `device_aliases: Mapping[str, str] | None = None`（`table_name -> display_name`，如 `{"sim_normal": "1# 变频电机", ...}`）
  - `extra_system_prompt: str | None = None`（用于注入当前精确北京时间、Web 对话纪律等）
  - `enable_plan_tool: bool = True`（注册 `update_plan`）
- **通用系统 Prompt 纪律**：
  1. **输出分流纪律**：
     - 多步分析/诊断/报告任务先调 `update_plan` 制定 3–6 步中文规划，推进时更新进度。
     - **任何包含工具调用的轮次中，严禁输出过程旁白（如“我先查询…”“格式有误重新提交…”）**，直接发起工具调用；仅在最终不再调用工具的轮次输出面向用户的正式完整回答。
  2. **设备名称隔离纪律**：
     - 面向用户的规划标题、正文、表格与图表标题一律使用设备显示名（如 `3# 变频电机`），严禁暴露底层表名（如 `sim_f30002_overvoltage`）或由表名猜测故障。
  3. **智能默认时间窗与主动澄清纪律**：
     - 以系统注入的当前北京时间为基准，无需为查当前时间额外发工具调用。
     - 用户未指定时间时：**日常查询/故障排查默认最近 1 小时（`last_seconds=3600`）**；**运行状态报告默认最近 1 天（`last_seconds=86400`）**，并在回答中注明统计时段。
     - 当既无默认设备、用户提问也未指明目标设备时，**直接向用户简短询问目标设备**（列出可选设备名称，或询问是否巡检全部设备），不再盲扫 4 张表。
- **重写 `operational-report/SKILL.md`（6 章节模板 + ECharts 规范）**：
  1. **一、综合健康结论**：健康评级徽章（`🟢 运行健康` / `🟡 存在隐患` / `🔴 高风险需干预`）+ 设备名称 + 统计时段（北京时间）+ 2–3 句核心结论（先说结论与影响，再说性质是偶发还是系统周期性问题）。
  2. **二、运行状态与可用率**：嵌入 `type: "donut"` 状态分布环图 + 精简状态表（时长换算为 `h` / `min`，非纯秒数）+ 1–2 句状态解读。
  3. **三、故障与报警态势**：若存在故障或报警，嵌入 `type: "bar"` 故障/报警时间分布柱状图 + 触发规律提炼 + 典型事件过程简表 + 结合手册的中文机理分析（英文原句与页码以精炼引用 `[文档号 · P页码]` 标注）。若无事件则简洁确认“本时段无故障与报警触发”。
  4. **四、关键运行参数评估**：嵌入 `type: "line"` 核心信号趋势折线图（**数值必须逐点来自 `summarize_device_health.trend_buckets` 或 `summarize_telemetry.buckets`，严禁编造数据点！**）+ 精简参数评估表（中文参数名、单位、均值、峰谷范围、最新值、状态判定 `正常 / 偏高 / 越限`；移除表内长 `ref` 和行 ID）。
  5. **五、运维排查与整改建议**：按 `P0 立即核查` / `P1 计划排查` / `P2 持续观察` 分级列出可执行现场检查项与参数核对点（如 `p1121`、`r0949` 等）。
  6. **六、数据说明与核验附注**：精简列出数据覆盖率、缺口/保留期、手册适用边界与关键追溯点，置于文末不干扰正文阅读。

---

## 3. 后端改造规范（`backend/`）

### 3.1 统一设备台账服务（`backend/app/services/device_registry.py`）
- 集中定义 4 台设备台账（取代 `telemetry_service.py` 中的故障剧透 `SOURCES` 字典）：

| `table_name` | `device_id` | `display_name` | `model_series` | `profile_version` |
|---|---|---|---|---|
| `sim_normal` | `DEV-01` | `1# 变频电机` | `SINAMICS G120` | `g120_sim_v1` |
| `sim_f07900_blocked` | `DEV-02` | `2# 变频电机` | `SINAMICS G120` | `g120_sim_v1` |
| `sim_f30002_overvoltage` | `DEV-03` | `3# 变频电机` | `SINAMICS G120` | `g120_sim_v1` |
| `sim_f07011_overtemp` | `DEV-04` | `4# 变频电机` | `SINAMICS G120` | `g120_sim_v1` |

- `GET /api/v1/telemetry/sources` 返回项格式（向下兼容旧字段）：
  ```json
  {
    "items": [
      {
        "table_name": "sim_normal",
        "device_id": "DEV-01",
        "display_name": "1# 变频电机",
        "description": "1# 变频电机",
        "model_series": "SINAMICS G120",
        "profile_version": "g120_sim_v1"
      }
    ]
  }
  ```

### 3.2 Agent 工厂与会话默认策略
- **`backend/app/services/session_service.py`**：
  - 新建会话（`create()`）默认值调整为：`default_window_mode="none"`, `default_last_seconds=None`, `manual_scope="all"`。
  - 保留 `PATCH /api/v1/sessions/{id}` 对历史字段的兼容校验，不破坏已有 API 测试与数据库迁移。
- **`backend/app/services/agent_factory.py`**：
  - 每次构建 Agent 时传入：
    - `device_aliases`（来自 `device_registry`）
    - `extra_system_prompt`：动态注入**当前北京时间**（`datetime.now(ZoneInfo("Asia/Shanghai"))` 精确到秒）、设备台账说明、默认时间窗策略（查询 1h / 报告 24h）与未指定设备时主动澄清规则；
    - `max_run_seconds=settings.agent_max_run_seconds`（在 `config.py` 中新增配置项，默认 `180.0` 秒，防止卡死占锁）。
  - 删除或精简与“自动默认窗/主动询问”冲突的 `_UnscopedWindowProvider` 硬编码提示；当 `options.window.mode == "none"` 且 `options.source` 已选时，明确告知当前目标设备的**显示名称与映射表名**。

### 3.3 SSE 规划事件与后端性能修复
- **`backend/app/services/run_events.py`**：
  - 监听 `assistant_tool_calls` 与 `tool_end`：当检测到 `update_plan` 调用且成功返回 `details` 时，立即推送结构化 SSE 事件：
    ```json
    event: plan_update
    data: {"run_id": "...", "sequence": 4, "turn": 1, "goal": "...", "steps": [...]}
    ```
  - 其余工具在 `tool_start` / `tool_end` 事件中继续按现有协议推送，兼容所有既有 SSE 测试。
- **`backend/app/api/v1/traces.py` & `backend/app/services/diagnosis_service.py`**：
  - `GET /api/v1/traces` 新增可选查询参数 `session_id: str | None = None`，在 SQL 层叠加 `RunTrace.session_id == session_id`（同时维持 `user_scoped_query` 强隔离），彻底消除前端循环拉取全量分页的 N+1 问题。
- **`backend/app/services/telemetry_service.py`**：
  - 为只读 `metadata()` 增加按 `(table_name, profile_version)` 的轻量 TTL 内存缓存（如 10 分钟），减少重复查库。

---

## 4. 前端改造规范（`frontend/`）

### 4.1 主对话流纯净呈现（思考过程与最终回答分离）
- **历史消息分组投影**（新增纯逻辑模块 `frontend/src/lib/conversationView.ts`，便于完整单元测试）：
  - 将 `session.messages` 按“用户提问 → 一次或多次 Agent 轮次”归组：
    - **主对话流**：只渲染 `user` 消息，以及每组中**最终回答**（最后一个 `role === "assistant"` 且无 `tool_calls_json` 的消息；若运行因错误/取消中断而没有最终回答，展示紧凑错误/中断提示与“继续生成”入口）。
    - **过程数据**：组内所有 `tool_calls_json?.length > 0` 的 `assistant` 消息（含可能残留的旁白文本）以及 `tool_result` 消息，全部提取为该组对应的 `RunProcess`（包含 `goal`、`steps`、工具状态与总耗时），**绝不在主对话流中以正文或折叠卡片堆砌**。
    - 每条最终回答上方渲染一枚极简可点击状态胶囊（例如 `已完成 5 步分析 · 查看过程 ›`），点击即可展开右侧面板回看该轮规划详情。
- **流式阶段防闪烁缓冲**：
  - 在 `WorkspacePage.tsx` 维护当前流式 `turn` 的实时状态：
    - 收到 `plan_update` → 立即更新右侧面板的规划清单；
    - 收到 `assistant_tool_calls` → 立即标记该 `turn` 为“过程轮次”，将其已收到的任何 `text_delta` 归入右侧过程备注并从主对话流移除；
    - 仅当某个 `turn` 未触发 `assistant_tool_calls` 时，其 `text_delta` 作为最终回答流式呈现在主对话流中；
    - 当 `running` 且尚未产生最终回答文本时，在主对话流底部展示低调单行状态提示（如当前正在执行的规划步骤名：`正在汇总 3# 变频电机近一周运行健康指标…`）。
- **最终回答增强**：
  - 每条最终助手回答底部提供简洁操作条：**「复制回答」**（点击后显示可见“已复制”反馈）与 **「导出 Markdown」**（下载 `.md` 文件）。

### 4.2 右侧「分析规划与进度」面板（自动展开 + 答完自动收起）
- **新建组件**：`frontend/src/components/ThinkingPlanPanel.tsx`。
- **界面结构**：
  - 顶部栏：标题 `分析规划` + 进度徽章（如 `进行中 3/5` / `已完成`）+ 关闭按钮。
  - 任务目标卡：展示当前 `goal`。
  - 垂直步骤时间线（Stepper）：展示每一步的序号/状态图标（`pending` / `in_progress` 脉冲动效 / `done` 绿勾 / `failed` 红叉）、步骤标题、阶段摘要 `detail`，以及当前执行中工具的简明中文动作名；仅在底部提供低调折叠入口可按需展开工具摘要，绝不默认铺开原始 JSON。
  - **无 `update_plan` 降级**：若历史或简单问答未调用 `update_plan` 但调用了工具，自动用 `toolDisplayName()` 投影为清晰步骤列表。
- **自动显隐状态机**：
  - 空白会话 / 打开历史会话：**默认收起**（`inspectorOpen = false`），主对话区享有宽屏阅读宽度（`max-width: 860px`）。
  - 发起新提问 / `running` 变为 `true` 且收到规划或工具事件时：**自动展开**右侧面板（若用户在本次运行中手动点关闭，则尊重手动状态不再强弹）。
  - 收到 `run_end` 后：展示完成态停留 **`1000ms`**，随后若用户未手动锁定面板，则**自动平滑收起**右侧面板！
  - 用户点击顶栏按钮或某条历史回答上方的「查看过程」胶囊：手动展开并定位到该轮次的分析规划。
- **下线组件与入口**：
  - 工作台右侧移除 `实时遥测` Tab（`TelemetryChartPanel`）、移除 `DiagnosisEvidencePanel` 常驻展示、移除 `原文` 常驻 Tab 与默认挂载的 `TraceWaterfallPanel`。
  - **手册 PDF 原文溯源**：在 `Markdown.tsx` 中将手册页码引用（如 `[A5E33839529 · P905]` 或带鉴权 PDF 链接）识别为可点击引用徽章，点击后打开按需 `<Modal>` / 抽屉复用 `CitationPreview` + `PdfViewerPanel` 预览原文（不常驻占位）。

### 4.3 Markdown 内嵌交互式 ECharts 图表（`ReportChart.tsx`）
- **升级 `frontend/src/components/Chart.tsx`**：
  - 引入并注册 `PieChart`、`MarkPointComponent`、`TitleComponent`；
  - `useEffect` 拆分为实例初始化（挂载时一次）与 `chart.setOption(option, true)`（`option` 变化时增量更新），消除重建闪烁。
- **新建 `frontend/src/components/ReportChart.tsx`**：
  - 声明式安全 Schema 白名单（零函数执行、零 XSS 风险）：
    ```ts
    export interface ReportChartSpec {
      type: "donut" | "bar" | "line";
      title: string;
      subtitle?: string;
      // donut:
      items?: { name: string; value: number; unit?: string; color?: string }[];
      // bar / line:
      xAxis?: string[];
      yAxes?: { name?: string; min?: number; max?: number }[];
      series?: {
        name: string;
        data: (number | null)[];
        unit?: string;
        yAxisIndex?: number;
        color?: string;
        area?: boolean;
      }[];
      markLines?: { yAxis: number; yAxisIndex?: number; label?: string; color?: string }[];
    }
    ```
  - 统一样式规范：沿用冷白精密工业配色（钴蓝 `#2563eb`、青绿 `#0f8a64`、琥珀 `#d97706`、工业红 `#dc2626`、中性灰 `#64748b`），开启 `tooltip: { trigger: "axis" | "item", confine: true }` 与等宽数值显示，鼠标悬浮实时读取精确数据；容器自适应宽度。
- **接入 `frontend/src/components/Markdown.tsx`**：
  - 拦截 `className === "language-chart"` 的围栏代码块，渲染 `<ReportChart raw={code} streaming={isStreaming} />`。
  - **流式容错**：当 `streaming === true` 且 JSON 尚未完整闭合时，显示精致图表骨架卡（`正在生成交互图表…`），绝不闪出残缺 JSON；非流式状态下若解析失败，显示紧凑降级提示。
  - `/reports` 报告详情弹窗复用 `<Markdown>`，自动获得交互式 ECharts 渲染能力。

### 4.4 输入区瘦身与全站设备名统一
- **`frontend/src/components/SessionContext.tsx`**：
  - 删除时间窗 Popover 与手册范围 Popover；
  - 仅保留 1 枚 **「目标设备」** 微胶囊：显示 `deviceDisplayName(session.default_source, sources) || "自动识别设备"`；下拉项展示 `由问题自动识别` + `1# 变频电机` ～ `4# 变频电机`（副标 `DEV-01 · SINAMICS G120`），彻底隐藏 `sim_*` 表名。
- **全站设备名工具函数**（`frontend/src/lib/devices.ts`）：
  - 在 `SessionContext`、`ReportsPage`（筛选框 + 卡片来源标签）、`DiagnosisEvidencePanel` 中统一替换为设备显示名。
  - 更新空白会话快捷提问建议（如 `检查 3# 变频电机最近 1 小时运行状态`、`生成 3# 变频电机近一周运行状态报告`、`查询 F30002 故障原因与排查步骤`、`巡检 1#～4# 变频电机今日健康概况`）。

### 4.5 高价值交互缺陷收口（P1 清单）
1. **停止生成可靠化**：`running` 期间按钮始终可点；点击立即调 `controller.current?.abort()`，若已拿到 `activeRun` 同步调用 `sessionsApi.abort(activeRun)`；在 `AppLayout` 切换路由/会话或 `ActiveConversation` 卸载时若仍在运行，主动调用 `sessionsApi.abort(activeRun)` 避免后台僵尸任务。
2. **流式智能吸底滚动**：追踪 `.chat-messages` 滚动距离，仅在用户距底部 `< 80px` 时跟随流式输出滚动。
3. **重命名与会话交互**：重命名增加 `Esc` 与取消按钮、同步外部自动标题变更；重置会话同步清理当前面板状态；`Ctrl+K` 新建会话触发侧栏列表刷新。
4. **搜索防抖**：会话、手册、报告、用户搜索框统一加 `250ms` 防抖。
5. **自研确认弹窗 & 全局 `ErrorBoundary`**：替换原生 `window.confirm` 为自研 `<ConfirmModal>`；在 `main.tsx` 路由外包一层 `ErrorBoundary`。
6. **可见复制反馈**：`EvidenceReference` 与回答复制按钮点击后展示可见 `"已复制"` 状态提示（持续 1.5s）。

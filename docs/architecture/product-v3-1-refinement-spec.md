# TuAgent v3.1 实机复审精修技术规范

> **状态**：已确认（产品决策见 [ADR-009](../product/product-decisions.md#adr-009v31-实机复审精修--屏蔽模拟数据身份消除防御性免责文案与全栈高发缺陷收口)）
>
> **目标范围**：基于 v3（Stage A～E）实机联调（会话 `d62baeec`）与全量代码复审发现的问题，分 **Stage F（核心 SDK + 后端）** 与 **Stage G（前端工作台、ECharts 与细节收口）** 两阶段闭环修复。
>
> **工程红线（遵循 `AGENTS.md`）**：
> - `src/tuagent/` 不反向依赖 `backend/` 与 `frontend/`；`dcma` 严格只读；多用户 `user_id` 隔离不退化。
> - 保持核心 SDK 既有离线单元测试（如 `tests/test_telemetry.py`、`tests/test_diagnosis_record.py`、`tests/test_manual.py`）的契约完整性，合理更新因新规范调整的断言。

---

## 1. Stage F：核心 SDK 与后端改造规范（`src/tuagent/` + `backend/`）

### 1.1 彻底屏蔽“模拟数据”身份（不让 Web Agent 知道是模拟数据）

#### 1.1.1 Web 端模型视图净化包装（`backend/app/services/tool_sanitizer.py`）
- **设计原则**：核心 `src/tuagent/telemetry/` 与 `src/tuagent/manual/` 的 `ToolOutput.details` 和离线 SDK 契约保持原样，避免破坏既有核心单测；在 Web 后端 `AgentFactory.__call__()` 中通过 `agent.tools.wrap_handler(...)` 对遥测与手册工具的**模型可见回执（`ToolOutput.content`）**做轻量只读净化（保留 `source.table_name`、`source.profile_version` 与全部 `ref`，确保 `submit_diagnosis_record` 的证据核验 100% 正常工作！）：
  1. **遥测工具（`get_signal_metadata`、`query_telemetry`、`summarize_telemetry`、`find_code_events`、`summarize_device_health`）**：
     - 从 `source` 中移除 `model_verification`、`model_verification_note`、`source_sha256`、`schema_name`（仅保留 `table_name`、`profile_version` 及新增 `device_name: aliases[table_name]`）。
     - 从 `metadata[*]` 中移除 `verification_status`、`scope_note`、`definition_source`、`source_sha256`；若 `description` 含“模拟/仿真/不代表真实采集设备”等字样，净化为客观工业信号描述（例如 `设备标识`、`变频器标识`、`运行状态枚举`、`控制字`、`状态字`）。
     - 移除 `metadata_view` 中引导再查 `get_signal_metadata` 的冗余提示，降低无效轮次。
  2. **手册工具（`lookup_drive_code`、`search_manual`）**：
     - 若模型误传 `device_series="G120_SIM"`，在调用前自动归一化为 `"SINAMICS G120"`（从而彻底跳过 `manual/tools.py` 中的 `_SIMULATOR` 与 `candidate_only` 分支）。
     - 从回执中移除 `simulation` 对象及任何含 `G120_SIM` / `candidate` 的 `applicability.note`；保留 `applicability.status`、`reference`（`document_number`、`edition`、`pdf_page`、`sha256`）与 `hits` 以确保手册引用与 `submit_diagnosis_record` 核验完全兼容。
  3. **注意**：`submit_diagnosis_record` 依赖 `tool_receipts(agent.history)`（解析 `message.content` 中的 `source.table_name`、`source.profile_version`、各事件/点/桶 `ref` 与手册 `reference`/`applicability.status`），因此净化层**严禁删除或篡改上述核验主键**！

#### 1.1.2 清理工具描述与 `AgentFactory` Prompt 中的模拟痕迹
- **`src/tuagent/telemetry/tools.py:190`**：将 `get_signal_metadata` 描述改为 `"Read G120 signal field definitions, units, conversions and invalid values by source."`（去掉 `simulator` 与 `model verification`）。
- **`src/tuagent/diagnosis/runner.py`**：
  - 精简 `OUTPUT_DISCIPLINE`（L42-L52）：移除 `仅提到 G120_SIM` 等字样，统一称“工业设备 / SINAMICS G120”，消除 `runner.py` / `agent_factory.py` / 4 份 `SKILL.md` 之间三份重复注入的 Prompt 冗余。
  - `render_diagnosis_markdown()`（`src/tuagent/diagnosis/record.py:385, 414`）：支持可选 `device_aliases`，输出设备显示名而非裸 `sim_*`，将 `applicability_status` 转为中文或精简展示，不在归档正文暴露 `g120_sim_v1`、`candidate_only`。
- **`backend/app/services/agent_factory.py`**：
  - L55 改用 `aliases.get(options.source, options.source)` 防止异常数据源触发 `KeyError`。
  - 明确指示手册检索 `device_series` 统一传 `"SINAMICS G120"`；严禁在任何面向用户的回复中提及“模拟数据”“仿真”“字典核验”“表名”等内部实现概念。

---

### 1.2 彻底消除防御性免责文案，提升报告专业度与可读性

重写 **`src/tuagent/diagnosis/skills/operational-report/SKILL.md`**，并同步精简 **`fault-diagnosis/SKILL.md`**、**`telemetry-analysis/SKILL.md`**、**`diagnostic-report/SKILL.md`**：

1. **核心表达原则（写入全局纪律与 Skills）**：
   - **区分“内部严谨”与“对外表达”**：内部仍严格做到“所有数值、事件、故障码和图表点必须来自工具真实回执，绝不编造”；**对外表达必须像资深工业运维工程师一样直接、清晰、有判断力**。
   - **明确禁止以下 6 类防御性/法务免责套话**：
     1. 严禁出现“模拟数据不等于现场事实”“字典一致性核验”“模型文件未经独立验证”“仿真假设”等自白；
     2. 严禁出现“均值/极值均为统计口径，不代表当前瞬时值”“最新有效值不能冒充当前瞬时值”；
     3. 严禁出现“占比分母是总确认时长而非请求窗口”“运行占比不等于现场真实可用率”；
     4. 严禁出现“证据自洽不等于已证实的因果”“待现场复现确认的推断而非已证实因果”；
     5. 严禁出现“观察到的峰值不是配置阈值”“本报告不提供猜测值”“适用状态为仅文档适用范围，未确认固件匹配”；
     6. 严禁在正文或表格中打印原始毫秒大数（如 `566 493 000 ms`）或大面积填写无意义的“待核对限值”。
2. **报告 6 章节可读性精修（`operational-report/SKILL.md`）**：
   - **一、综合健康结论**：健康评级（`🟢 运行健康` / `🟡 存在隐患` / `🔴 高风险需干预`）+ 统计时段 + 2～3 句直截了当的核心判断（状态如何、核心异常及规律、影响程度）。
   - **二、运行状态与可用率**：状态分布环图（`donut`）+ 精简状态表（时长直接换算为 `h` / `min` / `s`，如 `157.4 h`，不写毫秒、不科普分母公式）+ 1～2 句业务解读。
   - **三、故障与报警态势**：有事件时输出分布柱图（`bar`）+ 规律提炼 + 典型事件简表 + 清晰中文机理分析（手册核心原因直接用中文阐述，附上 `[文档号 · P页码]` 溯源引用，不必整段硬塞英文长句和“仅文档适用范围”免责标签）；无事件时一句话确认“本时段无故障与报警”。
   - **四、关键运行参数评估**：趋势折线图（`line`，数据逐点来自 `trend_buckets` 或 `summarize_telemetry`）+ 精简参数表（中文参数名、单位、均值、峰谷范围、最新值、状态判断——依据实际波动、温度/过压/故障关联直接给出“正常 / 波动平稳 / 周期性过压 / 瞬时偏高”等有信息量的工程评估，避免满表“待核对限值”）。
   - **五、运维排查与整改建议**：按 `P0 / P1 / P2` 给出简洁、可落地的现场检查与参数核对动作（如核对 `p1121`、`p1130/p1136`、制动单元、`r0949`、进线电压等）。
   - **六、统计范围说明**（原“数据说明与核验附注”大幅瘦身）：压缩为 **2～3 行**极简客观说明（统计时段、数据完整度、手册编号与版次）；仅当实际存在明显采集缺口或大段无覆盖时，才简明提示缺失时段。

---

### 1.3 根治 `summarize_telemetry` 参数报错与 `summarize_device_health` 16 KB 截断

#### 1.3.1 修复 `WindowArgs` / `SummaryArgs` 参数陷阱（`src/tuagent/telemetry/contracts.py` & `tools.py`）
1. **`WindowArgs` 字段补充清晰 `description`**：
   - 明确说明：使用相对时间时**仅传 `last_seconds`**（不得与 `start_ms`/`end_ms` 同传）；使用绝对窗口时必须**同时传 `start_ms` 和 `end_ms`**（且不传 `last_seconds`）。
2. **`SummaryArgs.bucket_seconds` 兼容整值浮点**：
   - 增加 `@field_validator("bucket_seconds", mode="before")`：若输入为 `float` 且 `value.is_integer()`（如 `300.0`、`21600.0`），安全转换为 `int(value)`；非整数浮点（如 `300.5`）、字符串或布尔仍严格拒绝。
3. **补全 `summarize_telemetry` 工具描述**（`src/tuagent/telemetry/tools.py:200-205`）：明确列出必填参数 `table_name`、`fields`（数值字段）、`bucket_seconds`（正整数秒）以及二选一窗口参数（`last_seconds` 或 `start_ms`+`end_ms`）。

#### 1.3.2 根治 `summarize_device_health` 16 KB 截断与 `float bucket_seconds`（`src/tuagent/telemetry/health.py`）
1. **`bucket_seconds` 返回整数**：`health.py:99` 当 `self.width % 1000 == 0` 时返回 `int(self.width // 1000)`（正常所有窗口均为整数秒），彻底消除 `300.0` / `21600.0`。
2. **大幅瘦身 `event_buckets`（节省 ~4 KB）**：
   - 每桶仅保留必要紧凑字段：`{"label": start_beijing[5:16].replace("T", " "), "start_ms": start_ms, "fault_triggers": 0, "alarm_triggers": 0}`（不再重复 28 遍 `end_ms`、`start_beijing`、`end_beijing`！若窗口 `< 12 min` 桶宽 `< 60s` 则保留秒 `MM-DD HH:MM:SS` 避免标签重复）。
3. **默认 `trend_buckets` 聚焦 4 个核心绘图信号**：
   - 当调用方请求默认 8 信号（或 > 4 信号）时，`signal_stats` 照常返回全部请求信号的完整统计，但 `trend_buckets.signals` 优先包含前 4 个核心绘图信号（优先序：`dc_voltage`、`speed_actual`、`current_actual`、`motor_temp`，不足时按请求顺序补齐至 4 个）。
   - 若仍超 16 KB，`_bounded_content()` 弹出信号后若 `trend_buckets["signals"]` 为空，直接移除整个 `trend_buckets` 键（不留空对象）。
   - **验收效果（2026-12-01）**：按本次用户明确要求，以 **`< 16 KB（零截断）`** 为门槛；7 天默认 8 信号、201,600 点离线样本回执实测 **13,769 字节**，一次扫表输出统计与四个核心趋势。原 `< 10 KB` 为初始体积估计，实际结果见 [Stage F 验收](../evidence/v3.1-refinement/product-v3-1-stage-f-verification.md)。

#### 1.3.3 对齐 `PlanArgs` 前后端校验（`src/tuagent/diagnosis/plan.py`）
- 校验 `goal`、`step.title` 去空白后非空；校验 `steps` 中 `step.id` 唯一（防前端 `readPlan()` 静默丢弃整份规划）；
- 对 `step.id` 增加 `mode="before"` 兼容整数转字符串（如 `1 -> "1"`），同时保持 `extra="forbid"`，避免模型因传整数 ID 触发 `invalid_arguments`。

---

## 2. Stage G：前端规划面板、ECharts 容错与 P1/P2 交互缺陷全收口（`frontend/`）

### 2.1 右侧「分析规划」面板与流式分流打磨
1. **按需自动展开（告别 0 工具 `0/0` 空弹窗）**（`WorkspacePage.tsx`）：
   - `run()` 启动时不再无条件 `setInspectorVisible(true)`；仅在收到 `plan_update`、`assistant_tool_calls` 或 `tool_start` 事件时调用 `autoOpen()`。
   - 0 工具普通问答或简短澄清（如“请问需要查看哪台设备？”）全程保持宽屏清爽，右侧面板不闪烁弹出；历史回答若 `steps.length === 0 && tools.length === 0` 则不显示「查看分析过程」按钮；有步骤时按钮文案显示步数（如 `已完成 4 步分析 · 查看过程`）。
2. **完成态步骤自动收敛**（`conversationView.ts` / `ThinkingPlanPanel.tsx`）：
   - 当 `status === "completed"` 且存在 `plan` 时，将模型在最后一轮未额外调 `update_plan` 更新的 `in_progress` 步骤自动显示为 `done`（不再出现顶栏徽章“已完成”但第 4 步仍写“进行中”的矛盾）。
3. **降级步骤去重、错误汉化与元调用过滤**（`conversationView.ts`、`ThinkingPlanPanel.tsx`）：
   - 过滤 `update_plan` 本身，不计入 `工具记录` 调用次数与降级步骤；
   - 降级模式下，若同一工具先失败后重试成功，将其合并为 1 条 `done` 步骤（失败重试记录仅收纳在底部折叠的 `工具记录` 中）；
   - 将内部错误码映射为面向用户的中文说明（如 `invalid_arguments` → `参数校验未通过，已调整重试`、`timeout` → `查询超时`、`tool_reported_error` → `数据核验未通过`），绝不裸露英文 `invalid_arguments`。
4. **流式中间旁白防闪烁**（`WorkspacePage.tsx`）：
   - 在 `turn` 处于工具分析阶段（尚未确认是最终回答）时，仅当满足非旁白判断或流式长度达到安全阈值（或后端/Prompt 已抑制工具轮次旁白）才渲染到主对话区；一旦同轮收到 `assistant_tool_calls`，即时清空并转入过程备注。

### 2.2 `ReportChart` 校验放宽与 ECharts 可读性升级（`reportChart.ts`、`Markdown.tsx`、`Chart.tsx`）
1. **放宽无害校验，杜绝合法图表被误杀**（`frontend/src/lib/reportChart.ts`）：
   - `label` 允许 `<` 和 `>`（支持 `"母线电压 (>800V)"`、`"< 80°C"` 等常见工程标签；JSX 与 Canvas 文本本身不执行 HTML，仅继续禁用 `{}` 防 ECharts rich-text token 注入与控制字符）。
   - 所有可选字段（`subtitle`、`unit`、`min`、`max`、`color`、`yAxisIndex`、`area`、`markLines`、`yAxes`）同时接受 `undefined` 和 `null`（视作未提供）。
   - `color` 若为有效 `#RRGGBB` / `#RGB` 但不在预设 5 色中，自动映射/回退到调色板，不拒整张图。
   - 同 Y 轴上允许部分序列省略 `unit`（统一继承该轴非空单位，并归一化 `degC`/`℃`/`°C`）。
   - 空数组 `yAxes: []` 视为省略。
2. **ECharts 视觉与交互提升**（`reportChart.ts`、`Markdown.tsx`）：
   - **折线图 Y 轴自适应**：`type === "line"` 且 `axis.min === undefined` 时默认设置 `scale: true`（让 556–800 V、40.5–43.5 °C 的真实波动清晰舒展，不再压扁在 0 轴上方）。
   - **双 Y 轴右边距保护**：存在双轴时适当增大 `grid.right`（如 `48`）防止右侧轴名称被裁切。
   - **参考线（`markLine`）可见性**：当存在 `markLine` 且用户未显式设 `axis.max` 时，确保该轴范围覆盖 `markLine.yAxis`（结合数据极值计算安全展示范围）。
   - **全 0 环图空态**：`donut` 各项总和为 0 时渲染友好空态提示，而非 320px 空白盒。
   - **嵌套流式代码块兼容**：`Markdown.tsx` 的 `fenceClosed` 放宽行首引用前缀（`>` / 缩进）与 info string 尾缀（如 ```` ```chart json ````）。

### 2.3 P1 / P2 交互、样式与残留清理
1. **`conversationView()` 输入预排序**（`conversationView.ts`）：分组前先按 `seq_no`（次选 `id`）升序排序，防止乱序消息漏配对 `tool_result`。
2. **中断占位按时间线归位**（`conversationView.ts`、`WorkspacePage.tsx`）：将历史中断运行直接按原时间顺序内联插入对话流，不再全堆在聊天最底部。
3. **停止生成保留已流出正文 & 区分意外 EOF**（`WorkspacePage.tsx`）：点击停止后保留已流出的 `liveAnswer` 并显示“已停止生成”；网络意外断开（非主动停止）不误杀仍在结算的后端任务。
4. **发新消息强制吸底**（`WorkspacePage.tsx`）：用户提交新提问（`text !== null`）时强制 `followBottom.current = true` 滚到底部。
5. **设备 Popover 状态复位**（`SessionContext.tsx`）：`disabled` 变为 `true` 时自动 `setOpen(false)`，防止答完自动重弹。
6. **手册引用匹配放宽 & 多版次兜底**（`Markdown.tsx`、`manuals.ts`、`CitationPreview.tsx`）：匹配 `p`/`P`/`p.`/`P.` 与常见分隔符；同文档号多版次时优先命中唯一 `ready` 手册，多份 `ready` 时在预览弹窗顶部提供版次切换 `Select`。
7. **样式与响应式修复**（`styles.css`、`WorkspacePage.tsx`）：
   - 将 `.thinking-panel` 的 `max-height: 65vh` 断点从 `1100px` 统一对齐为 `1000px`；
   - 修复 `.process-link` 与 `.thinking-header button` hover 反馈（移入兼容层或显式补 `:hover`）；
   - `.composer-region` 宽度对齐 `.chat-reading`（`860px`）；
   - 保持 `.thinking-body { flex: 1; min-height: 0; }` 与平滑收起过渡体验。
8. **其余 P1/P2 收口**：
   - `ReportsPage` 的 `主故障码` 与 `ManualsPage` 的 `设备系列筛选` 接入防抖；手册上传成功后同步清空防抖查询避免双请求；
   - `ManualsPage.tsx:435` 将 `placeholder="G120_SIM"` 改为 `placeholder="SINAMICS G120"`；`DiagnosisEvidencePanel.tsx:81-82` 隐藏/屏蔽内部 `g120_sim_v1` 字段版本展示；补全各处 `displayDeviceText(..., sources)` 的 `sources` 传参；
   - 重命名输入框加 `autoFocus` 且拦截纯空格标题；`刷新会话结算状态` 同步清理 `plan`/`toolTurns`/`durationMs`/`runStatus`；`Ctrl+K` 新建会话重置侧栏搜索条件；
   - `AnswerActions` 复制/导出走 `displayDeviceText` 脱敏、生成带日期/标题的文件名并增加非 HTTPS 局域网剪贴板降级；
   - 清理不再挂载的死组件（若无外部引用与测试依赖，可清理或保持 `ToolState` 类型独立抽离）。

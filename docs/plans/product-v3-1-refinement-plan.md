# TuAgent v3.1 实机复审精修实施计划

> **关联技术规范**：[TuAgent v3.1 实机复审精修技术规范](../architecture/product-v3-1-refinement-spec.md)
>
> **关联决策记录**：[ADR-009](../product/product-decisions.md#adr-009v31-实机复审精修--屏蔽模拟数据身份消除防御性免责文案与全栈高发缺陷收口)
>
> **背景**：v3（Stage A～E）离线验收完成后，通过真实大模型实机联调（会话 `d62baeec`）与全栈代码复审定位到一批体验与稳定性缺陷。本计划拆分为 **Stage F（核心 SDK + 后端）** 与 **Stage G（前端体验与交互收口）** 共 2 个独立可验证、可回滚的原子阶段。

---

## 阶段总览

| 阶段 | 目标 | 核心改动范围 | 状态 |
|---|---|---|---|
| **Stage F** | 彻底屏蔽 Web Agent 的“模拟数据”身份、消除防御性免责文案、根治 `summarize_telemetry` 参数报错与 `summarize_device_health` 16 KB 截断 | `src/tuagent/telemetry/health.py`、`contracts.py`、`tools.py`、`src/tuagent/diagnosis/plan.py`、`runner.py`、`record.py`、`skills/*/SKILL.md`、`backend/app/services/tool_sanitizer.py`、`agent_factory.py`、`tests/`、`backend/tests/` | ✅ 已完成（2026-12-01） |
| **Stage G** | 规划面板按需展开/末步收敛/失败重试折叠与错误汉化、ECharts 容错与 Y 轴自适应、P1/P2 全栈交互缺陷收口与实机复验 | `frontend/src/lib/conversationView.ts`、`reportChart.ts`、`components/ThinkingPlanPanel.tsx`、`ReportChart.tsx`、`Markdown.tsx`、`SessionContext.tsx`、`AnswerActions.tsx`、`CitationPreview.tsx`、`DiagnosisEvidencePanel.tsx`、`pages/WorkspacePage.tsx`、`ReportsPage.tsx`、`ManualsPage.tsx`、`styles.css`、`frontend/e2e/` | ✅ 已完成（2026-12-01，模拟验收） |

---

## Stage F：核心 SDK 与后端体验精修（`src/tuagent/` + `backend/`）

### F.1 目标
1. 让 Web 端 Agent **完全不感知“模拟数据 / 仿真 / G120_SIM / 字典校验”**，以真实 SINAMICS G120 工业设备运维专家身份输出直接、专业、零防御性免责套话的报告与诊断。
2. 根治 `summarize_telemetry` 参数报错（`bucket_seconds` float/int 冲突、`end_ms + last_seconds` 误用）和 `summarize_device_health` 7 天/24h 必然超 16 KB 截断引发冗余扫表的问题。
3. 对齐 `PlanArgs` 前后端校验，避免 `update_plan` 报错或被前端静默丢弃。

### F.2 任务拆解
- [x] **修复 `summarize_device_health` 截断与 `float bucket_seconds`**（`src/tuagent/telemetry/health.py`）：
  - `bucket_seconds` 整秒时返回 `int`（如 `300`、`21600`），不再输出 `300.0` / `21600.0`；
  - 瘦身 `event_buckets`（仅留 `label`、`start_ms`、`fault_triggers`、`alarm_triggers`；桶宽 `< 60s` 时保留秒防止重复标签）；
  - 默认 `trend_buckets` 聚焦 4 个核心绘图信号（优先 `dc_voltage`、`speed_actual`、`current_actual`、`motor_temp`），确保 7 天默认 8 信号调用总响应 `< 16 KB` 不截断（按本次用户明确验收门槛）；
  - `_bounded_content()` 清空 `trend_buckets.signals` 后移除整个 `trend_buckets` 键。
- [x] **修复 `WindowArgs` / `SummaryArgs` 参数陷阱与工具描述**（`src/tuagent/telemetry/contracts.py`、`tools.py`）：
  - 为 `WindowArgs` 的 `start_ms`/`end_ms`/`last_seconds` 补充清晰互斥参数描述；
  - `SummaryArgs.bucket_seconds` 增加 `mode="before"` 兼容整值浮点（如 `300.0 -> 300`），非整数浮点/字符串/布尔继续拒绝；
  - 更新 `get_signal_metadata` 描述（去除 `simulator` 和 `model verification` 字眼）与 `summarize_telemetry` 描述（补清必填参数与互斥规则）。
- [x] **对齐 `PlanArgs` 校验**（`src/tuagent/diagnosis/plan.py`）：
  - 强制 `goal`/`title` 去空白后非空、`step.id` 唯一；允许整数 `id` 在 `mode="before"` 安全转为字符串。
- [x] **消除防御性文案与模拟自白**（`src/tuagent/diagnosis/skills/*/SKILL.md`、`runner.py`、`record.py`）：
  - 重写 `operational-report/SKILL.md` 并同步精简 `fault-diagnosis`、`telemetry-analysis`、`diagnostic-report` 与 `runner.py`：
    - 彻底删除“模拟数据”“仿真”“G120_SIM”“字典一致性核验”“不代表当前瞬时值”“不等于真实可用率”“非已证实因果”“仅文档适用范围”等防御性要求；
    - 明确区分“内部不编造数据”与“对外直接专业的工业工程师表达风格”；时长统一换算为 `h / min / s`；第六节瘦身为 2～3 行极简统计范围说明；
    - 清理 `runner.py` / `agent_factory.py` / `SKILL.md` 之间三份重复的通用纪律文本。
  - `record.py` 的 `render_diagnosis_markdown()` 支持可选 `device_aliases`，输出设备显示名并美化适用状态展示。
- [x] **新增 Web 端工具回执净化层**（新建 `backend/app/services/tool_sanitizer.py`，接入 `backend/app/services/agent_factory.py`）：
  - 包装遥测工具的 `ToolOutput.content`：剥离 `model_verification*`、`verification_status`、`scope_note`、`definition_source`、`source_sha256`、`schema_name`，净化含“模拟/仿真”的字段描述，同时保留 `table_name`、`profile_version` 与全部 `ref` 确保 `submit_diagnosis_record` 证据核验完全正常；
  - 包装手册工具：将误传的 `device_series="G120_SIM"` 归一化为 `"SINAMICS G120"`，并从回执中移除 `simulation` 块与含 `G120_SIM`/`candidate` 的 `applicability.note`；
  - `agent_factory.py:55` 改用 `aliases.get(options.source, options.source)`，Prompt 明确手册检索传 `SINAMICS G120`、严禁输出模拟或防御性免责套话。
- [x] **补充与更新核心及后端测试**（`tests/`、`backend/tests/`）：
  - 覆盖 7 天默认 8 信号 `summarize_device_health` 体积 `< 16 KB` 且 `content_truncated` 不为真、`bucket_seconds` 为严格 `int`；
  - 覆盖 `SummaryArgs` 接受 `300.0` 且拒绝 `300.5`；覆盖 `PlanArgs` 唯一 ID 与整数 ID 兼容；
  - 覆盖 `tool_sanitizer` 净化后不含 `simulator`/`模拟`/`dictionary_consistency_only`/`simulation_assumption` 且 `submit_diagnosis_record` 核验仍 100% 通过。

验收结果：核心 **145** 项、后端 **78** 项测试及两端 Ruff 全部通过；7 天默认 8 信号回执 **13,769 字节**，未截断。详见 [Stage F 验收证据](../evidence/v3.1-refinement/product-v3-1-stage-f-verification.md)。

### F.3 验收标准
```powershell
python -m unittest discover -s tests -v
ruff check .
cd backend
.venv\Scripts\pytest -v
.venv\Scripts\ruff check .
```
- 全部核心与后端测试、Ruff 检查零错误通过；严禁向根 `pyproject.toml` 引入 Web 依赖。
- 更新本计划（勾选 Stage F）与 `docs/progress/current-status.md`，执行原子本地 `git commit`（不 `git push`）。

---

## Stage G：前端规划面板、ECharts 与全栈交互缺陷收口（`frontend/`）

### G.1 目标
解决实机复审与前端代码审查发现的全部 P0/P1/P2 问题，让工作台在流式推理、规划进度、交互图表与二级页面上达到成熟工业产品水准。

### G.2 任务拆解
- [x] **规划面板与消息流分流精修**（`frontend/src/lib/conversationView.ts`、`ThinkingPlanPanel.tsx`、`WorkspacePage.tsx`）：
  - `conversationView()` 先按 `seq_no`（次选 `id`）排序再分组配对；
  - `run()` 启动不无条件打开右侧面板，仅在收到 `plan_update`、`assistant_tool_calls` 或 `tool_start` 时自动展开；0 工具问答不显示「查看分析过程」，有步骤时显示步数（如 `已完成 4 步分析 · 查看过程`）；
  - `completed` 运行自动将遗留的 `in_progress` 步骤收敛为 `done`；
  - 过滤 `update_plan` 不计入 `工具记录` 与降级步骤；降级步骤合并同类“先失败后重试成功”的工具，将内部错误码（如 `invalid_arguments`）映射为友好中文提示；
  - 历史中断运行按时间顺序内联插入对话流，不再全堆在聊天末尾；
  - 停止生成保留已流出的 `liveAnswer`；非主动中止的意外 EOF 不误杀后端任务；发送新提问强制吸底；修复流式工具轮次首句旁白闪烁。
- [x] **ECharts `ReportChart` 校验放宽与可读性升级**（`frontend/src/lib/reportChart.ts`、`ReportChart.tsx`、`Markdown.tsx`）：
  - 允许标签含 `<`/`>`、允许可选字段为 `null`、未知有效 hex 色回退调色板、同轴允许省略 `unit` 并归一化 `degC`/`℃`/`°C`、允许空 `yAxes: []`；
  - 折线图未指定 `min` 时默认启用 `scale: true`；双 Y 轴预留右边距防裁切；有 `markLine` 时确保轴范围覆盖参考线；全 0 环图渲染友好空态；兼容引用/缩进块内流式 `fenceClosed`。
- [x] **引用预览、输入区、样式与 P1/P2 杂项收口**：
  - `SessionContext.tsx`：`disabled` 为 `true` 时重置 `open` 为 `false`，防止答完重弹；
  - `Markdown.tsx` / `manuals.ts` / `CitationPreview.tsx`：放宽页码引用正则，同文档多版次优先命中唯一 `ready` 手册或在弹窗提供版次切换；
  - `styles.css`：`.thinking-panel` 断点从 `1100px` 统一对齐 `1000px`；修复 `.process-link` 与关闭按钮 hover 反馈；`.composer-region` 宽度对齐 `860px`；修复收起动画与 `.thinking-body` 滚动约束；
  - `ReportsPage`（`主故障码`）与 `ManualsPage`（`设备系列筛选`）补防抖，上传成功后同步清防抖避免双请求；
  - `ManualsPage.tsx:435` 替换 `G120_SIM` 为 `SINAMICS G120`；`DiagnosisEvidencePanel.tsx:81-82` 隐藏 `g120_sim_v1`；补齐各处 `displayDeviceText(..., sources)`；
  - 重命名加 `autoFocus` 并拦纯空格；`刷新会话结算状态` 清全量临时状态；`Ctrl+K` 新建重置侧栏筛选；`AnswerActions` 脱敏导出并加带日期文件名与非 HTTPS 剪贴板降级；按需清理已下线的死组件文件（保留 `ToolState` 独立类型导出）。
- [x] **补充单测与 E2E，完成全栈验证与留档**：
  - 补充前端 Vitest 单测覆盖规划收敛、重试折叠与中文错误码、0 工具不自动弹面板、`parseReportChart` 放宽规则与 `scale: true`、中断内联归位、停止保留文本、设备 Popover 复位等；
  - 跑通全仓三端完整验证（核心 `unittest` + `ruff`、后端 `pytest` + `ruff`、前端 `typecheck` + `lint` + `test` + `build` + `test:e2e`）；
  - 写入 `docs/evidence/v3.1-refinement/product-v3-1-refinement-verification.md`，勾选本计划全部完成项并更新 `docs/progress/current-status.md`。

### G.3 验收标准
```powershell
cd frontend
npm run typecheck
npm run lint
npm test
npm run build
npm run test:e2e -- --grep-invert "real FastAPI"
```
- 全仓三端测试、Lint、Typecheck、Build 与模拟 E2E 全部退出 0。
- 完成原子本地 `git commit`（不 `git push`）。

验收结果：核心 **145** 项、后端 **78** 项、前端 **199** 项单测与 **19** 项模拟 E2E 全部通过；根目录/后端 Ruff、TypeScript、ESLint、生产构建均退出 0。Stage G 仅修改前端与文档，无新增 npm 依赖。真实模型复验不包含在本轮按指令排除 `real FastAPI` 的验收内。详见 [v3.1 完整验证记录](../evidence/v3.1-refinement/product-v3-1-refinement-verification.md)。

---
name: operational-report
description: 根据工具回执生成六章节设备运行健康报告，含可追溯的状态、事件分布与信号趋势图表。
---

# 运行报告规程

优先调用 summarize_device_health，一次读取状态、事件、全部请求信号统计、trend_buckets 和 event_buckets。
四个核心趋势信号优先用于绘图；参数表可使用全部 signal_stats。只有缺少所需趋势时才在同一绝对窗口
调用 summarize_telemetry 补查。相对查询以首次 requested_range 固定窗口，七天以上分段且不重叠计数。
需要解释实际触发时加载 fault-diagnosis；正式归档时加载 diagnostic-report。证据引用保留在结构化记录中。

## 固定交付模板

按以下顺序保留六个二级章节，每章先给简短结论，再展示必要图表或表格。所有判断依据实际观测，
缺少关键数据时简述缺项，不为凑图或评级编造事实。

### 一、综合健康结论

标题为“设备显示名 · 运行状态报告”，注明北京时间统计时段。
选择 🟢 运行健康 / 🟡 存在隐患 / 🔴 高风险需干预，以 2–3 句直接说明运行状态、核心异常及影响。
无覆盖时写“数据不足，暂不评级”；偶发或周期性判断须有事件分布支持。

### 二、运行状态与可用率

从 status_breakdown 生成 donut 状态分布环图及精简状态表，列运行、停止、故障的确认时长与占比。
时长统一换算为 h / min / s，全图单位一致；占比直接使用 duration_ratio。
用 1–2 句解释运行连续性与停机影响；比例为空时标明无法计算并省略环图。

### 三、故障与报警态势

故障和报警分别取 new_trigger_count、主要代码及窗末状态。有确认触发时用 event_buckets 的
fault_triggers/alarm_triggers 绘制 bar 分布图，提炼集中时段与发生规律，典型事件简表列触发和清除时间。
跨窗延续另行说明，不计入新触发；计数均为零且无延续状态时写“本时段无故障与报警”。
中文解释同码手册的核心原因，附 [文档号 · P页码]，页码取 pdf_page；仅有计数时不推定具体事件原因。

### 四、关键运行参数评估

用 trend_buckets 或 summarize_telemetry.buckets 绘制 line 趋势图，每个点必须来自工具回执，严禁编造数据点。
参数表列中文参数名、单位、均值、峰谷范围、最新值与工程判断。根据波动、温升、事件时序给出
“波动平稳”“持续升温”“周期性尖峰”“故障伴随电压突升”等有依据的评价；有适用限值依据时判断越限。
禁止满表填充空泛的限值核对提示。采用规范单位，无效点与空桶保留 null。

### 五、运维排查与整改建议

按 P0 立即核查 / P1 计划排查 / P2 持续观察列出简洁可执行动作，说明检查对象及验证目标。
结合适用手册提出减速参数、制动单元、诊断值、进线电压或冷却系统检查；参数编号与设定依据取自工具。
没有紧急风险证据时不强行添加 P0。

### 六、统计范围说明

仅用 2–3 行列出统计时段、数据完整度以及手册编号与版次。
存在明显采集缺口时简述缺失时段；本节不重复前文分析与图表，不添加防御性免责套话。

## 受控 ECharts 声明规范

图表只允许语言标记为 chart 的围栏块（以三个反引号加 chart 开始，以三个反引号结束），内容为一个严格 JSON 对象，由展示层转换为 ECharts。禁止输出原始 ECharts option、JavaScript、函数、HTML、formatter、URL、注释、NaN 或 Infinity。
以下是字段说明，不是可复制的数据示例；实际 JSON 中只填工具回执中的数值，不输出占位符。

- 公共字段：type（donut / bar / line）、title（字符串）、可选 subtitle（字符串）。
- donut：items 数组，元素仅含 name、value（有限数值）、可选 unit、color。取 status_breakdown 的确认时长或占比；换算时全图单位一致且在附注明示。
- bar / line：xAxis 字符串数组；可选 yAxes 数组（最多两个轴，每项仅 name、min、max）；series 数组，每项仅 name、data、可选 unit、yAxisIndex（0 或 1）、color、area（布尔）。data 是数值或 null 数组，长度必须与 xAxis 相等。
- 可选 markLines：每项仅 yAxis（有限数值）、可选 yAxisIndex、label、color。仅在工具或适用手册提供阈值依据时添加，并说明来源。
- 允许颜色：#2563eb、#0f8a64、#d97706、#dc2626、#64748b。不得增加任意配置键。

状态图取 status_breakdown；事件图逐桶复制 event_buckets 的 label 与两类确认触发数；趋势图逐点复制 trend_buckets.labels 与所选信号的 mean/max/min 数组，或 summarize_telemetry.buckets 中同一指标。
所有序列必须采用同一时间网格；不合并不对齐的窗口，不用 max 替换 mean，不插值、不平滑补点、不把 null 改为 0。不同单位用双 Y 轴，超过两种单位时拆图或减少信号。
通常选择 2–3 张有证据的图。图数据缺失、被截断或无有效点时省略该图并简短说明，不能为了凑齐模板生成虚构曲线。

---
name: telemetry-analysis
description: 查询 G120 遥测、计算窗口指标、统计故障和报警次数，分析运行特征。
---

# 遥测分析规程

- 使用既定设备与时间窗。相对窗口只传 last_seconds；绝对窗口同时传 start_ms 和 end_ms，
  不与 last_seconds 混用。绝对窗口为 Unix 毫秒、左闭右开，展示时间使用回执北京时间。
- get_signal_metadata 提供字段定义、规范单位、换算与无效值；query_telemetry 提供原始采样。
  使用 valid 标记筛选有效值，原始点采用存储值与存储单位。历史页用 next_cursor 和原字段续读；
  stale_cursor 时按首次回执的绝对窗口重新查询，舍弃旧页。
- summarize_telemetry 必填 table_name、fields（数值字段）和 bucket_seconds（至少 3 的整数秒），
  并传上述二选一时间窗。统计值采用规范单位；趋势使用连续桶，精确峰值读取原始点。
  超限时长需提供同单位的阈值与来源；采样缺口和无效点会打断连续时长。
- find_code_events 区分 fault_code 与 alarm_code，保留代码前缀和前导零。确认新触发次数取
  new_trigger_count；区分锁存、跨窗延续、代码切换与清除，不能把重复带码采样计为多次触发。
- 按波动范围、变化趋势和异常时序给出有信息量的判断，如波动平稳、持续升温或周期性尖峰。
  结论引用相关有效采样或统计桶，附设备显示名、统计时段和单位。进气温度 -200 与 NULL 无效；
  无覆盖时简述缺失范围。读取失败须根据回执处理，不得把失败视为零事件。
- 内容截断时按提示续页、减少字段或在固定窗口内分段；仅补查问题所需明细。
  正式归档加载 diagnostic-report，运行报告加载 operational-report。

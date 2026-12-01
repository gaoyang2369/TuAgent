const toolNames: Record<string, string> = {
  update_plan: "更新分析规划",
  load_skill: "加载诊断技能", get_signal_metadata: "读取信号元数据",
  summarize_device_health: "设备运行健康统计", find_code_events: "检索故障与告警事件",
  summarize_telemetry: "遥测分段统计", query_telemetry: "查询遥测采样点",
  lookup_drive_code: "检索驱动故障码手册", search_manual: "检索技术手册片段",
  submit_diagnosis_record: "核验并归档诊断证据",
};
export function toolDisplayName(name: string): string {
  return Object.hasOwn(toolNames, name) ? toolNames[name] : name;
}

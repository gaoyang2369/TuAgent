import { Activity, ArrowUpRight, BookOpen, ChartNoAxesCombined, ClipboardList, TriangleAlert } from "lucide-react";
import type { Source } from "../api/types";
import { deviceDisplayName } from "../lib/devices";
import { useTelemetryOverview } from "../lib/telemetryOverview";

export default function DiagnosticSuggestions({ target, sources, disabled, onSend }: {
  target: string | null; sources: Source[]; disabled: boolean; onSend: (text: string) => void;
}) {
  const overview = useTelemetryOverview();
  const devices = overview.error ? [] : overview.data?.items ?? [];
  const selected = devices.find((item) => item.table_name === target);
  const candidate = target === null
    ? devices.find((item) => item.active_fault) ?? devices.find((item) => item.active_alarm)
    : selected;
  const device = deviceDisplayName(target, sources) || "3# 变频电机";
  const code = candidate?.active_fault || candidate?.active_alarm;
  const issue = candidate?.active_fault ? "故障" : "报警";
  const manualSubject = selected && code ? `${code} ${issue}` : "F30002 故障";
  const cards = [
    candidate && code ? { icon: TriangleAlert, title: `排查活跃${issue}`,
      text: `排查 ${deviceDisplayName(candidate.table_name, sources)} 当前${issue} ${code}` } :
      { icon: Activity, title: "运行状态", text: `检查 ${device} 最近 1 小时运行状态` },
    { icon: ChartNoAxesCombined, title: "运行报告", text: `生成 ${device} 近一周运行状态报告` },
    { icon: BookOpen, title: "故障手册", text: `查询 ${manualSubject}原因与排查步骤` },
    { icon: ClipboardList, title: "健康巡检", text: `巡检 ${target ? device : "1#～4# 变频电机"} 今日健康概况` },
  ];
  return <div className="suggestions">{cards.map(({ icon: Icon, title, text }) =>
    <button type="button" key={title} disabled={disabled} onClick={() => onSend(text)}>
      <strong><Icon size={15} aria-hidden="true" />{title}</strong><span>{text}</span>
      <ArrowUpRight className="suggestion-arrow" size={15} aria-hidden="true" />
    </button>)}</div>;
}

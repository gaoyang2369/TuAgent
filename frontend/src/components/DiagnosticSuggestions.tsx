import { Activity, ArrowUpRight, BookOpen, ChartNoAxesCombined, ClipboardList, TriangleAlert } from "lucide-react";
import type { Source } from "../api/types";
import { deviceDisplayName } from "../lib/devices";
import { useTelemetryOverview } from "../lib/telemetryOverview";

export default function DiagnosticSuggestions({ target, sources, guest, unassigned, allowed, disabled, onSend }: {
  guest: boolean; unassigned: boolean; allowed: string[];
  target: string | null; sources: Source[]; disabled: boolean; onSend: (text: string) => void;
}) {
  const overview = useTelemetryOverview();
  const devices = overview.error ? [] : overview.data?.items ?? [];
  const selected = devices.find((item) => item.table_name === target);
  const candidate = target === null
    ? devices.find((item) => item.active_fault) ?? devices.find((item) => item.active_alarm)
    : selected;
  const defaultDevice = allowed.includes("sim_f30002_overvoltage") ? "sim_f30002_overvoltage" : allowed[0];
  const device = deviceDisplayName(target || defaultDevice, sources);
  const code = candidate?.active_fault || candidate?.active_alarm;
  const issue = candidate?.active_fault ? "故障" : "报警";
  const manualSubject = selected && code ? `${code} ${issue}` : "F30002 故障";
  const lookup = { icon: BookOpen, title: "故障码查询", text: `查询手册中 ${manualSubject}的含义` };
  const cards = unassigned ? [lookup] : guest ? [
    lookup,
    { icon: ChartNoAxesCombined, title: "近期数据统计", text: `统计 ${device} 最近 1 小时的直流母线电压` },
    { icon: ClipboardList, title: "事件次数查询", text: `查询 ${device} 今日故障与报警触发次数` },
  ] : [
    candidate && code ? { icon: TriangleAlert, title: `排查活跃${issue}`,
      text: `排查 ${deviceDisplayName(candidate.table_name, sources)} 当前${issue} ${code}` } :
      { icon: Activity, title: "运行状态", text: `检查 ${device} 最近 1 小时运行状态` },
    { icon: ChartNoAxesCombined, title: "运行报告", text: `生成 ${device} 近一周运行状态报告` },
    { icon: BookOpen, title: "故障手册", text: `查询 ${manualSubject}原因与排查步骤` },
    { icon: ClipboardList, title: "健康巡检", text: `巡检 ${target ? device : "全部负责设备"} 今日健康概况` },
  ];
  return <div className="suggestions">{cards.map(({ icon: Icon, title, text }) =>
    <button type="button" key={title} disabled={disabled} onClick={() => onSend(text)}>
      <strong><Icon size={15} aria-hidden="true" />{title}</strong><span>{text}</span>
      <ArrowUpRight className="suggestion-arrow" size={15} aria-hidden="true" />
    </button>)}</div>;
}

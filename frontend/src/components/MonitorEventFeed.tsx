import { useState } from "react";
import { CheckCircle2, Crosshair, Sparkles } from "lucide-react";
import type { CodeField, Health, TelemetryEvent } from "../api/types";
import { beijingTime, eventStart, eventState, formatDuration, isTrigger } from "../lib/telemetrySignals";

export default function MonitorEventFeed({ events, health, aggregated, truncated, onFocus, onDiagnose, onBucket, busy }: {
  events: TelemetryEvent[]; health?: Health; aggregated: boolean; truncated?: boolean; busy: boolean;
  onFocus: (event: TelemetryEvent) => void; onDiagnose?: (event: TelemetryEvent) => void;
  onBucket: (start: number, end: number) => void;
}) {
  const [filter, setFilter] = useState<CodeField | "all">("all");
  const visible = events.filter((event) => filter === "all" || event.code_field === filter);
  const buckets = (health?.event_buckets ?? []).filter((bucket) => (filter !== "alarm_code" && bucket.fault_triggers > 0) || (filter !== "fault_code" && bucket.alarm_triggers > 0));
  return <aside className="monitor-feed monitor-card" aria-label="故障与报警时间线">
    <header><h2>故障与报警</h2><span className="monitor-count">{aggregated ? "按时段汇总" : `${visible.length} 条事件`}</span></header>
    <div className="monitor-filter" role="group" aria-label="事件筛选">{([ ["all", "全部"], ["fault_code", "故障"], ["alarm_code", "报警"] ] as const).map(([key, text]) => <button key={key} aria-pressed={filter === key} onClick={() => setFilter(key)}>{text}</button>)}</div>
    {truncated && <p className="monitor-hint">事件较多，当前展示部分记录。可缩短时间窗查看。</p>}
    <div className="monitor-events">
      {aggregated ? <>
        {([ ["fault_code", health?.fault_summary], ["alarm_code", health?.alarm_summary] ] as const).map(([field, summary]) => {
          const latest = summary?.latest_confirmed_trigger;
          return latest && (filter === "all" || filter === field) ? <div key={field} className="monitor-latest"><small>最近{field === "fault_code" ? "故障" : "报警"}</small><strong className="mono">{latest.code}</strong><time>{beijingTime(latest.trigger.timestamp_ms, true)}</time><button onClick={() => onBucket(latest.trigger.timestamp_ms - 450_000, latest.trigger.timestamp_ms + 450_000)}>查看高清事件</button></div> : null;
        })}
        {buckets.slice().reverse().map((bucket) => <button key={bucket.start_ms} className="monitor-bucket" aria-label={`下钻 ${beijingTime(bucket.start_ms, true)} 事件时段`} onClick={() => onBucket(bucket.start_ms, bucket.start_ms + (health?.trend_buckets?.bucket_seconds ?? 300) * 1000)}><time>{beijingTime(bucket.start_ms, true)}</time><span><b className="fault-text">{bucket.fault_triggers} 故障</b><b className="warn-text">{bucket.alarm_triggers} 报警</b><Crosshair size={14} /></span></button>)}
      </> : visible.map((event) => <article key={event.ref} className={`monitor-event ${event.code_field === "fault_code" ? "fault" : "warn"}`}>
        <div className="monitor-event-heading"><strong className="mono">{event.code}</strong><span className="monitor-state">{eventState(event)}</span></div>
        <div className="monitor-event-time"><span>{isTrigger(event) ? "触发" : "首见"} <time>{beijingTime(eventStart(event), true)}</time></span><span>已确认持续 {formatDuration(event.confirmed_duration_in_window_ms / 1000)}</span>{event.start_boundary === "continued_from_before_window" && event.end_boundary === "window_open" && <span>活跃中</span>}</div>
        <div className="monitor-event-actions"><button onClick={() => onFocus(event)}><Crosshair size={13} />定位波形</button>{onDiagnose && <button disabled={busy} onClick={() => onDiagnose(event)}><Sparkles size={13} />AI 诊断</button>}</div>
      </article>)}
      {!(aggregated ? buckets.length : visible.length) && <div className="monitor-empty"><CheckCircle2 size={24} /><p>本时段暂无{filter === "fault_code" ? "故障" : filter === "alarm_code" ? "报警" : "故障与报警"}触发</p></div>}
    </div>
  </aside>;
}

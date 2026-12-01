import { useMemo } from "react";
import { Waves } from "lucide-react";
import type { DiagnosisDetail, SessionDetail } from "../api/types";
import { extractLiveEvidence, formatBeijingRange } from "../lib/liveEvidence";
import type { ToolState } from "./ToolCallTimeline";
import DiagnosisEvidencePanel, { type CitationHandler } from "./DiagnosisEvidencePanel";
import TraceWaterfallPanel from "./TraceWaterfallPanel";
import { Select } from "./primitives";
import { Badge, Empty, ErrorNotice, Loading } from "./ui";

const preferredSignals = ["dc_voltage", "speed_actual", "current_actual", "motor_temp", "torque_actual"];
const states = { pending: "待执行", running: "运行中", success: "成功", error: "失败" };
const metric = (value: number | null) => value === null ? "—" : value.toLocaleString("zh-CN", { maximumFractionDigits: 3 });
export interface LiveAnalysisPanelProps {
  session: SessionDetail;
  tools: ToolState[];
  running: boolean;
  diagnosis?: DiagnosisDetail;
  liveRecord?: DiagnosisDetail;
  recordId: string;
  onRecordChange: (id: string) => void;
  diagnosisLoading?: boolean;
  diagnosisError?: unknown;
  onCitation: CitationHandler;
  onWaveform: () => void;
  runId?: string;
  revision: number;
}
export default function LiveAnalysisPanel({ session, tools, running, diagnosis, liveRecord, recordId,
  onRecordChange, diagnosisLoading, diagnosisError, onCitation, onWaveform, runId, revision }: LiveAnalysisPanelProps) {
  const evidence = useMemo(() => extractLiveEvidence(session.messages, tools), [session.messages, tools]);
  const { healthSnapshot: health, eventSnapshots, manualHits, steps } = evidence;
  const records = [...session.diagnosis_records];
  if (liveRecord && !records.some((record) => record.id === liveRecord.id)) records.unshift(liveRecord);
  const hasRecord = records.length > 0 || !!diagnosis;
  const signals = health ? Object.entries(health.signalStats).sort(([a], [b]) => {
    const rank = (name: string) => preferredSignals.includes(name) ? preferredSignals.indexOf(name) : preferredSignals.length;
    return rank(a) - rank(b);
  }).slice(0, 6) : [];
  return <div className="live-analysis">
    {hasRecord && <section aria-label="正式归档诊断证据">
      {records.length > 1 && <div className="record-selector"><Select size="sm" aria-label="选择诊断记录" value={recordId}
        onChange={onRecordChange} options={records.map((record) => ({ value: record.id, label: record.title }))} /></div>}
      <ErrorNotice error={diagnosisError} />
      {diagnosis ? <DiagnosisEvidencePanel diagnosis={diagnosis} onCitation={onCitation} /> :
        diagnosisLoading ? <Loading text="正在读取归档…" /> : <p className="muted">归档证据暂未加载</p>}
    </section>}
    {health && <section className="snapshot-card" aria-label="设备健康快照">
      <div className="panel-actions"><h3>设备健康快照</h3><button onClick={onWaveform}><Waves size={14} />查看波形</button></div>
      <p className="mono">{health.tableName || "设备未指定"}</p>
      {health.requestedRangeBeijing && <p className="snapshot-range" title={health.requestedRangeBeijing}>北京时间 · {formatBeijingRange(health.requestedRangeBeijing)}</p>}
      <div className="status-ratio-bar" aria-hidden="true">{(["RUNNING", "STOPPED", "FAULT"] as const).map((state) =>
        <span key={state} className={state.toLowerCase()} style={{ width: `${(health.statusBreakdown[state].durationRatio ?? 0) * 100}%` }} />)}</div>
      <div className="status-legend tabular-nums">{(["RUNNING", "STOPPED", "FAULT"] as const).map((state) =>
        <span key={state}>{state} <strong>{health.statusBreakdown[state].durationRatio === null ? "—" : `${(health.statusBreakdown[state].durationRatio! * 100).toFixed(1)}%`}</strong></span>)}</div>
      <div className="snapshot-counts tabular-nums"><Badge tone={health.faultNewTriggers !== null && health.faultNewTriggers > 0 ? "red" : undefined}>新故障 {metric(health.faultNewTriggers)}</Badge><Badge tone={health.alarmNewTriggers !== null && health.alarmNewTriggers > 0 ? "amber" : undefined}>新告警 {metric(health.alarmNewTriggers)}</Badge></div>
      <div className="signal-stats tabular-nums">{signals.map(([name, stats]) => <div key={name}>
        <code>{name}</code><strong>{metric(stats.latest)} <small>{stats.unit}</small></strong>
        <small>最小 {metric(stats.min)} · 最大 {metric(stats.max)}</small>
      </div>)}</div>
    </section>}
    {eventSnapshots.length > 0 && <section className="snapshot-card" aria-label="事件检索快照"><h3>事件检索</h3>
      {eventSnapshots.map((event, index) => <article className="snapshot-item" key={index}>
        <code>{event.codeField || "事件"}{event.targetCode ? ` · ${event.targetCode}` : ""}</code>
        <p className="tabular-nums">确认新触发 {metric(event.newTriggerCount)} 次 · 总事件 {metric(event.eventCount)}</p>
        {event.latestTrigger && <small>最近触发 {event.latestTrigger.code || "—"} · {event.latestTrigger.timeBeijing ||
          (event.latestTrigger.timestampMs !== null ? new Date(event.latestTrigger.timestampMs).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false }) : "时间待核实")}（北京时间）</small>}
      </article>)}
    </section>}
    {manualHits.length > 0 && <section className="snapshot-card" aria-label="手册命中快照"><h3>手册命中</h3>
      {manualHits.map((hit, index) => <article className="snapshot-item" key={index}>
        {hit.code && <code className="code-badge">{hit.code}</code>}<p>{hit.excerpt}</p>
        {hit.documentNumber && hit.edition && hit.pdfPage ? <button className="citation-link"
          onClick={() => onCitation(hit.documentNumber!, hit.edition!, hit.pdfPage!)}>[{hit.documentNumber} · P{hit.pdfPage}]</button> :
          <small>{hit.documentNumber || "文档待核实"}{hit.pdfPage ? ` · P${hit.pdfPage}` : ""}</small>}
        {hit.edition && <small>版次 {hit.edition}</small>}
      </article>)}
    </section>}
    {(running || steps.length > 0) && <section className="snapshot-card" aria-label="实时执行步骤"><h3>{running ? "正在分析" : "最近检查步骤"}</h3>
      {steps.length ? <ol className="live-steps">{steps.map((step, index) => <li key={`${step.runId}:${step.id}:${index}`}>
        <span className={`step-dot ${step.state}`} aria-hidden="true" />
        <div><strong>{step.displayName}</strong><small>{step.argumentSummary}</small>{step.error && <small className="red-text">{step.error}</small>}</div>
        <span className="step-state tabular-nums">{states[step.state]}{step.durationMs !== null && <small>{metric(step.durationMs)} ms</small>}</span>
      </li>)}</ol> : <p className="muted" role="status">正在等待工具调用…</p>}
    </section>}
    {!hasRecord && !health && !eventSnapshots.length && !manualHits.length && !steps.length && !running &&
      <Empty title="等待分析线索">开始提问后，工具步骤与证据将在这里汇集。</Empty>}
    <details className="trace-disclosure"><summary>运行链路与耗时</summary>
      <TraceWaterfallPanel sessionId={session.id} runId={runId} revision={revision} />
    </details>
  </div>;
}

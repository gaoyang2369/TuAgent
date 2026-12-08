import { lazy, Suspense, useCallback, useMemo, useRef, useState } from "react";
import VoiceOverlay from "../components/VoiceOverlay";
import VoiceControl from "../components/VoiceControl";
import { useVoiceAssistant } from "../lib/voice/useVoiceAssistant";
import { handoffVoice } from "../lib/voice/handoff";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ArrowLeft, Crosshair, Pause, Play, RefreshCw, Settings2, Sparkles, X } from "lucide-react";
import { hasPermission, useAuth } from "../store/auth";
import { Empty } from "../components/ui";
import { sessionsApi } from "../api/sessions";
import type { Health, TelemetryEvent, TelemetrySnapshot } from "../api/types";
import type { ChartClick } from "../components/Chart";
import MonitorDeviceStrip from "../components/MonitorDeviceStrip";
import MonitorEventFeed from "../components/MonitorEventFeed";
import MonitorSignalTable from "../components/MonitorSignalTable";
import { Popover } from "../components/primitives";
import { deviceDisplayName } from "../lib/devices";
import { longMonitorChart, shortMonitorChart } from "../lib/monitorChart";
import { beijingTime, CHART_SIGNALS, eventEnd, eventStart, formatDuration, formatNumber, MONITOR_DEVICES, MONITOR_WINDOWS, PRESETS, relativeTime, SIGNAL_GROUPS, SIGNALS, type MonitorWindow, type SignalName } from "../lib/telemetrySignals";
import { useTelemetryOverview } from "../lib/telemetryOverview";
import { useMonitorData } from "../lib/useMonitorData";
import { usePageVisible } from "../lib/usePageVisible";
const Chart = lazy(() => import("../components/Chart"));
type Range = { start_ms: number; end_ms: number };

export default function MonitorPage() {
  const [params, setParams] = useSearchParams();
  const user = useAuth((s) => s.user);
  const overview = useTelemetryOverview();
  const devices = MONITOR_DEVICES.filter((table) =>
    user?.allowed_sources?.includes(table) && (!overview.data || overview.data.items.some((d) => d.table_name === table)));
  const device = devices.find((table) => table === params.get("device")) ?? devices[0];
  if (!device) return <section className="page-content"><h1>实时监控</h1><Empty title="暂未分配负责设备">请联系管理员分配设备后查看实时监控。</Empty></section>;
  const windowName = Object.hasOwn(MONITOR_WINDOWS, params.get("window") ?? "") ? params.get("window") as MonitorWindow : "1h";
  return <MonitorView key={`${device}:${windowName}`} table={device} devices={devices} canDiagnose={hasPermission(user, "agent:diagnose")} windowName={windowName}
    onSelect={(table, window) => setParams({ device: table, window }, { replace: true })} />;
}
function MonitorView({ table, devices, canDiagnose, windowName, onSelect }: { table: string; devices: string[]; canDiagnose: boolean; windowName: MonitorWindow; onSelect: (table: string, window: MonitorWindow) => void }) {
  const overview = useTelemetryOverview(), visible = usePageVisible(), navigate = useNavigate();
  const userId = useAuth((state) => state.user?.id);
  const voice = useVoiceAssistant({ question: async (text, standby) => {
    if (!userId) return;
    const nonce = handoffVoice({ text, source: table, standby, userId });
    await navigate("/workspace", { state: { voiceHandoff: nonce } });
  } });
  const [preset, setPreset] = useState("core"), [custom, setCustom] = useState<SignalName[]>(["dc_voltage", "speed_actual", "current_actual", "motor_temp"]);
  const [paused, setPaused] = useState(false), [range, setRange] = useState<Range | null>(null), [zoom, setZoom] = useState<Range | null>(null);
  const [drillLabel, setDrillLabel] = useState("");
  const [busy, setBusy] = useState(false), [diagnosisError, setDiagnosisError] = useState(false);
  const creating = useRef(false);
  const long = MONITOR_WINDOWS[windowName] > 3600 && !range;
  const panels = useMemo<[SignalName[], SignalName[]]>(() => preset === "custom" ? [custom.slice(0, Math.ceil(custom.length / 2)), custom.slice(Math.ceil(custom.length / 2))] : PRESETS[preset].panels, [preset, custom]);
  const fields = useMemo(() => panels.flat(), [panels]);
  const data = useMonitorData({ table, windowName, fields, range, live: !paused && !long && !range && overview.failures < 3, visible });
  const live = !paused && !long && !range && visible && !data.failed && overview.failures < 3;
  const snapshot = overview.data?.items.find((item) => item.table_name === table);
  const events = data.events?.events ?? [];
  const option = useMemo(() => long ? longMonitorChart(data.health ?? { status: "", status_breakdown: {} as Health["status_breakdown"], fault_summary: { new_trigger_count: 0 }, alarm_summary: { new_trigger_count: 0 } }) : data.series ? shortMonitorChart(data.series, data.events?.events ?? [], panels) : {}, [long, data.health, data.series, data.events, panels]);
  const cancel = data.cancel;
  const pauseZoom = useCallback(() => { setPaused(true); cancel(); }, [cancel]);
  function restore() {
    overview.refresh();
    if (MONITOR_WINDOWS[windowName] > 3600) { onSelect(table, "1h"); return; }
    const wasRange = !!range;
    setPaused(false); setRange(null); setZoom(null); setDrillLabel("");
    if (!wasRange) data.refresh();
  }
  function drill(start: number, end: number, label: string) {
    data.cancel(); setPaused(true); setZoom(null);
    setRange({ start_ms: Math.max(0, Math.floor(start)), end_ms: Math.floor(Math.max(start + 3000, end)) }); setDrillLabel(label);
  }
  function focus(event: TelemetryEvent) {
    const start = eventStart(event), end = eventEnd(event);
    if (long) drill(start - 450_000, start + 450_000, `${event.code} 触发前后 15 分钟`);
    else if (data.series?.downsampled) drill(start - 120_000, end + 120_000, `${event.code} 事件前后 2 分钟`);
    else { data.cancel(); setPaused(true); setZoom({ start_ms: Math.max(data.series?.requested_range.start_ms ?? 0, start - 120_000), end_ms: Math.min(data.series?.requested_range.end_ms ?? end + 120_000, end + 120_000) }); }
  }
  const clickBucket = (event: ChartClick) => {
    if (!long || event.seriesType !== "bar" || event.dataIndex === undefined) return;
    const bucket = data.health?.event_buckets?.[event.dataIndex];
    if (bucket && (bucket.fault_triggers || bucket.alarm_triggers)) drill(bucket.start_ms, bucket.start_ms + (data.health?.trend_buckets?.bucket_seconds ?? 300) * 1000, `${beijingTime(bucket.start_ms, true)} 事件时段`);
  };
  async function diagnose(event?: TelemetryEvent) {
    if (!canDiagnose || creating.current) return;
    creating.current = true; setBusy(true); setDiagnosisError(false);
    const name = deviceDisplayName(table);
    const prompt = event ? `分析 ${name}在 ${beijingTime(eventStart(event), true)} ${event.start_boundary === "observed_trigger" || event.start_boundary === "code_change" ? "触发" : "观测到"}的 ${event.code} ${event.code_field === "fault_code" ? "故障" : "报警"}（已确认持续 ${formatDuration(event.confirmed_duration_in_window_ms / 1000)}），结合该时刻前后 10 分钟的关键运行参数波动与设备手册，给出故障原因与排查步骤。` : `检查 ${name}最近 ${windowName === "15m" ? "15 分钟" : windowName === "7d" ? "7 天" : `${windowName.slice(0, -1)} 小时`}的运行状态、关键参数波动及故障报警情况。`;
    try {
      const session = await sessionsApi.create({ default_source: table, title: `${name} · ${event?.code ?? "运行状态诊断"}` });
      await navigate(`/workspace?session=${encodeURIComponent(session.id)}`, { state: { prefillPrompt: prompt, refreshSessions: session.id } });
    } catch { setDiagnosisError(true); } finally { creating.current = false; setBusy(false); }
  }
  const statusText = live ? `实时 · ${formatDuration(snapshot?.lag_seconds)}` : `${!visible ? "已暂停 · 页面隐藏" : data.failed || overview.failures >= 3 ? "已暂停 · 连接中断" : long ? "已暂停 · 历史浏览" : range ? "已暂停 · 时段下钻" : "已暂停 · 波形聚焦"} · 恢复实时`;
  return <div className="monitor-page">
    <header className="monitor-toolbar"><div className="monitor-title"><h1>实时监控</h1><button className={`monitor-live ${live ? "is-live" : ""}`} onClick={live ? () => { setPaused(true); data.cancel(); } : restore} aria-label={live ? "暂停实时" : "恢复实时"}>{live ? <Pause size={12} /> : <Play size={12} />}{statusText}</button><time className="monitor-read-time">{beijingTime(snapshot?.latest_timestamp_ms)}</time></div>
      <VoiceControl {...voice} />
      <VoiceOverlay {...voice} />
      <div className="monitor-toolbar-actions"><div className="monitor-windows" role="group" aria-label="监控时间窗">{(Object.keys(MONITOR_WINDOWS) as MonitorWindow[]).map((window) => <button key={window} aria-pressed={windowName === window} onClick={() => onSelect(table, window)}>{window}</button>)}</div><button aria-label="刷新监控数据" title="刷新监控数据" onClick={() => { overview.refresh(); data.refresh(); }}><RefreshCw size={15} className={data.loading ? "spinning" : ""} /></button>{canDiagnose && <button className="primary monitor-diagnose" disabled={busy} onClick={() => void diagnose()}><Sparkles size={14} />AI 诊断</button>}</div>
    </header>
    <div className="monitor-body">
      {(overview.error || data.error) && <div className="monitor-error" role="alert">{data.failed || overview.failures >= 3 ? "连续读取失败，已暂停自动刷新。" : "数据刷新失败，当前保留上次读取结果。"}<button onClick={restore}>重新连接</button></div>}
      {diagnosisError && <div className="monitor-error" role="alert">诊断会话创建失败，请重试。<button onClick={() => setDiagnosisError(false)} aria-label="关闭会话错误"><X size={14} /></button></div>}
      {data.notice.length > 0 && <div className={`monitor-notice ${data.notice[0].code_field === "fault_code" ? "fault" : "warn"}`} role="status"><span>{deviceDisplayName(table)} 新触发{data.notice[0].code_field === "fault_code" ? "故障" : "报警"} <b className="mono">{data.notice[0].code}</b>（{beijingTime(eventStart(data.notice[0]))}）{data.notice.length > 1 ? ` · 另 ${data.notice.length - 1} 条` : ""}</span><button onClick={() => focus(data.notice[0])}><Crosshair size={13} />定位波形</button>{canDiagnose && <button disabled={busy} onClick={() => void diagnose(data.notice[0])}>AI 诊断</button>}<button aria-label="关闭新事件通知" onClick={data.dismiss}><X size={14} /></button></div>}
      <MonitorDeviceStrip devices={devices} overview={overview.data} selected={table} onSelect={(device) => onSelect(device, windowName)} />
      <div className="monitor-section-label"><h2>{deviceDisplayName(table)}</h2><span>SINAMICS G120 <span aria-hidden="true">/</span> {range ? "局部时段" : windowName} 运行概览</span></div>
      <MonitorKpis snapshot={snapshot} health={data.health} now={overview.data?.read_at_ms ?? Date.now()} />
      <div className="monitor-workspace"><section className="monitor-wave monitor-card">
        <header className="monitor-wave-header"><div className="monitor-presets" role="group" aria-label="波形场景">{Object.entries(PRESETS).map(([key, item]) => <button key={key} disabled={long} aria-pressed={preset === key} onClick={() => setPreset(key)}>{item.label}</button>)}
          <Popover align="end" trigger={(props) => <button {...props} disabled={long} aria-label="自定义信号" aria-pressed={preset === "custom"}><Settings2 size={13} />自定义</button>}><div className="monitor-custom"><strong>自定义信号 <small>{custom.length} / 6</small></strong>{SIGNAL_GROUPS.slice(0, 3).map((group, index) => <fieldset key={group}><legend>{group}</legend>{CHART_SIGNALS.filter((name) => SIGNALS[name].group === index).map((name) => <label key={name}><input type="checkbox" checked={custom.includes(name)} disabled={!custom.includes(name) && custom.length >= 6 || custom.includes(name) && custom.length <= 1} onChange={(event) => { setCustom((value) => event.target.checked ? [...value, name] : value.filter((field) => field !== name)); setPreset("custom"); }} />{SIGNALS[name].label}</label>)}</fieldset>)}</div></Popover>
        </div></header>
        {range && <div className="monitor-breadcrumb"><span>正在查看 {drillLabel}高清波形</span><button onClick={() => { setRange(null); setZoom(null); setDrillLabel(""); setPaused(true); }}><ArrowLeft size={13} />返回 {windowName} 总览</button></div>}
        <div className="monitor-chart-caption"><span>{long ? "核心趋势 · 均值与峰谷包络" : "运行状态与双联波形"}</span><span className="monitor-chart-key"><i className="fault-line" />故障<i className="alarm-line" />报警{long ? " · 点击事件柱下钻" : " · 阴影为持续区间"}</span></div>
        {data.loading && !data.health ? <div className="monitor-chart-loading" role="status">正在读取运行数据…</div> : !data.health ? <div className="monitor-chart-loading">暂无运行数据</div> : <Suspense fallback={<div className="monitor-chart-loading">正在加载波形…</div>}><Chart option={option} label={long ? "运行趋势与事件频次" : "实时双联波形"} height={long ? 560 : 470} onDataZoom={long ? undefined : pauseZoom} onChartClick={clickBucket} zoomRange={long ? undefined : zoom} /></Suspense>}
        <footer className="monitor-chart-footer"><span>{long ? "聚合数据 · 点击时段查看高清曲线" : `北京时间 · ${data.series?.points.length ?? 0} 个采样点${data.series?.downsampled ? " · 已降采样" : ""}`}</span>{data.loading && data.health && <span>正在刷新…</span>}</footer>
      </section><MonitorEventFeed events={events} health={data.health} aggregated={windowName === "7d" && !range} truncated={data.events?.events_truncated} busy={busy} onFocus={focus} onDiagnose={canDiagnose ? diagnose : undefined} onBucket={(start, end) => drill(start, end, `${beijingTime(start, true)} 时段`)} /></div>
      <MonitorSignalTable snapshot={snapshot} health={data.health} />
    </div>
  </div>;
}
function MonitorKpis({ snapshot, health, now }: { snapshot?: TelemetrySnapshot; health?: Health; now: number }) {
  const signals = snapshot?.signals, stats = health?.signal_stats;
  const ratio = health?.status_breakdown.RUNNING?.duration_ratio;
  const latest = [health?.fault_summary.latest_confirmed_trigger, health?.alarm_summary.latest_confirmed_trigger].filter((event) => event != null).sort((a, b) => b.trigger.timestamp_ms - a.trigger.timestamp_ms)[0];
  return <div className="monitor-kpis">
    <div className="monitor-kpi"><span>运行状态与可用率</span><strong>{snapshot?.status === "RUNNING" ? "运行中" : snapshot?.status === "STOPPED" ? "停机" : snapshot?.status === "FAULT" ? "故障" : "—"}<small>{ratio == null ? "—" : `${formatNumber(ratio * 100)}%`}</small></strong><div className="monitor-state-bar" aria-label="运行、停止、故障占比">{(["RUNNING", "STOPPED", "FAULT"] as const).map((state) => <span key={state} className={state.toLowerCase()} style={{ width: `${(health?.status_breakdown[state]?.duration_ratio ?? 0) * 100}%` }} title={`${state === "RUNNING" ? "运行" : state === "STOPPED" ? "停止" : "故障"} ${formatNumber((health?.status_breakdown[state]?.duration_ratio ?? 0) * 100)}%`} />)}</div></div>
    <div className="monitor-kpi"><span>直流母线电压</span><strong>{formatNumber(signals?.dc_voltage)}<small>V</small></strong><small>均 {formatNumber(stats?.dc_voltage?.mean)} / 峰 {formatNumber(stats?.dc_voltage?.max?.value)} V</small></div>
    <div className="monitor-kpi"><span>实际转速与电流</span><strong>{formatNumber(signals?.speed_actual, 0)}<small>rpm</small></strong><small>{formatNumber(signals?.current_actual)} A · 负载 {formatNumber(signals?.motor_load_rate)}%</small></div>
    <div className="monitor-kpi"><span>电机温度</span><strong>{formatNumber(signals?.motor_temp)}<small>°C</small></strong><small>变频器 {formatNumber(signals?.inverter_temp)}°C · 进风 {formatNumber(signals?.air_intake_temp === -200 ? null : signals?.air_intake_temp)}°C</small></div>
    <div className="monitor-kpi"><span>故障与报警态势</span><strong><b className="fault-text">{health?.fault_summary.new_trigger_count ?? "—"}</b><small>故障</small><b className="warn-text">{health?.alarm_summary.new_trigger_count ?? "—"}</b><small>报警</small></strong><small>{latest ? `${latest.code} · ${relativeTime(latest.trigger.timestamp_ms, now)}` : "暂无确认触发"}</small></div>
  </div>;
}

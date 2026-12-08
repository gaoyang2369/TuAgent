import type { TelemetryOverview } from "../api/types";
import { deviceDisplayName } from "../lib/devices";
import { beijingTime, formatDuration, formatNumber, MONITOR_DEVICES } from "../lib/telemetrySignals";

export default function MonitorDeviceStrip({ overview, devices, selected, onSelect }: {
  overview?: TelemetryOverview; devices: string[]; selected: string; onSelect: (table: string) => void;
}) {
  return <div className="monitor-device-strip" aria-label="设备总览">
    {devices.map((table) => {
      const item = overview?.items.find((device) => device.table_name === table);
      const name = deviceDisplayName(table);
      const tone = item?.active_fault ? "fault" : item?.active_alarm ? "warn" : "neutral";
      const recentTone = tone === "neutral" ? item?.recent_summary.fault_trigger_count ? "recent-fault" : item?.recent_summary.alarm_trigger_count ? "recent-warn" : "" : "";
      const state = !item ? "正在读取" : item.online_status === "offline" ? "采集断流" : item.active_fault ? `故障 ${item.active_fault}` : item.active_alarm ? `报警 ${item.active_alarm}` : item.status === "RUNNING" ? "运行中" : item.status === "STOPPED" ? "停机" : item.status === "FAULT" ? "故障" : "状态未知";
      return <button key={table} className={`monitor-device ${tone} ${recentTone}`} aria-pressed={table === selected} aria-label={`选择 ${name}`} onClick={() => onSelect(table)}>
        <div className="monitor-device-heading"><strong title={name}>{name}</strong><span className={`monitor-state ${tone}`}>{state}</span></div>
        <div className="monitor-device-reading"><span>{formatNumber(item?.signals.dc_voltage)} <small>V</small></span><span>{formatNumber(item?.signals.speed_actual, 0)} <small>rpm</small></span><span>{formatNumber(item?.signals.motor_temp)} <small>°C</small></span></div>
        <div className="monitor-device-meta"><span className="mono">{item?.device_id ?? `DEV-0${MONITOR_DEVICES.findIndex((key) => key === table) + 1}`}</span><span title={`最近采样 ${beijingTime(item?.latest_timestamp_ms, true)}`}><i className={`online-dot ${item?.online_status ?? "offline"}`} />{item?.online_status === "online" ? `实时 · ${formatDuration(item.lag_seconds)}` : item?.online_status === "delayed" ? `延迟 ${formatDuration(item.lag_seconds)}` : "无实时采样"}</span></div>
        {!!(item?.recent_summary.fault_trigger_count || item?.recent_summary.alarm_trigger_count) && <div className="monitor-recent">近 1h <span>{item.recent_summary.fault_trigger_count} 故障</span> / <span>{item.recent_summary.alarm_trigger_count} 报警</span></div>}
      </button>;
    })}
  </div>;
}

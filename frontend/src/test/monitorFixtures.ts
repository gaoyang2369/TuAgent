import type { Health, Series, TelemetryEvent, TelemetryEvents, TelemetryOverview } from "../api/types";
import { MONITOR_DEVICES, SIGNAL_NAMES, SIGNALS } from "../lib/telemetrySignals";
export const monitorNow = 1796132875000;
const stamp = (ms: number) => ({ id: ms, timestamp_ms: ms, time_beijing: new Date(ms).toISOString() });
export function monitorOverview(now = monitorNow): TelemetryOverview {
  return { read_at_ms: now, read_at_beijing: new Date(now).toISOString(), summary_window_seconds: 3600,
    items: MONITOR_DEVICES.map((table, index) => ({ table_name: table, display_name: `${index + 1}# 变频电机`, device_id: `DEV-0${index + 1}`, model_series: "SINAMICS G120",
      online_status: index === 3 ? "delayed" : "online", lag_seconds: index === 3 ? 25 : 3,
      latest_timestamp_ms: now - (index === 3 ? 25 : 3) * 1000, latest_time_beijing: new Date(now - 3000).toISOString(),
      status: index === 2 ? "FAULT" : "RUNNING", fault_code: index === 2 ? "F30002" : "0", alarm_code: index === 1 ? "A07910" : "0",
      active_fault: index === 2 ? "F30002" : null, active_alarm: index === 1 ? "A07910" : null,
      signals: { ...Object.fromEntries(SIGNAL_NAMES.map((name) => [name, 1])), dc_voltage: 556.24 + index, speed_actual: 978.6, current_actual: 1.06, motor_temp: 41.1 + index, inverter_temp: 38.2, inverter_radiator_temp: 38.5, air_intake_temp: null, motor_load_rate: 57.7, inverter_load_rate: 45.9, actual_power: 0.02, feedback_power: 0, control_word: "5247", status_word: index === 1 ? "695" : "567", system_run_time: 612480 },
      recent_summary: { fault_trigger_count: index === 2 ? 2 : 0, alarm_trigger_count: index === 1 ? 1 : 0,
        latest_fault: index === 2 ? { code: "F30002", timestamp_ms: now - 420_000, time_beijing: new Date(now - 420_000).toISOString() } : null, latest_alarm: null },
    })) };
}
export function monitorEvents(table = MONITOR_DEVICES[2] as string, start = monitorNow - 3600_000, end = monitorNow): TelemetryEvents {
  const at = (part: number) => Math.floor(start + (end - start) * part);
  function event(code: string, alarm: boolean, from: number, until: number, boundary = "observed_trigger", ending = "observed_clear"): TelemetryEvent {
    return { ref: `${table}/${code}/${from}`, code, code_field: alarm ? "alarm_code" : "fault_code", start_boundary: boundary, end_boundary: ending,
      first_observed: stamp(from), last_observed: stamp(until), trigger: boundary === "observed_trigger" ? stamp(from) : null,
      clear: ending === "observed_clear" ? stamp(until) : null, confirmed_duration_in_window_ms: Math.max(0, until - Math.max(start, from)) };
  }
  return { table_name: table, code_field: "all", requested_range: { start_ms: start, end_ms: end }, events_truncated: false,
    events: [event("F30002", false, at(0.6), end - 3000, "observed_trigger", "window_open"), event("A07910", true, at(0.28), at(0.45)), event("F07011", false, at(0.15), at(0.2)), event("F07900", false, start - 3000, at(0.08), "continued_from_before_window")] };
}
export function monitorSeries(table = MONITOR_DEVICES[2] as string, start = monitorNow - 3600_000, end = monitorNow, fields = ["dc_voltage", "speed_actual", "current_actual", "motor_temp", "status"], maxPoints = 120): Series {
  const baseline: Record<string, number> = { dc_voltage: 556, speed_actual: 980, speed_setpoint: 980, current_actual: 1.06, motor_temp: 41, inverter_temp: 38, inverter_radiator_temp: 39, air_intake_temp: 25, motor_load_rate: 58, inverter_load_rate: 46, torque_actual: 0.23, torque_setpoint: 0.25, field_current: 1, torque_current: 0.14, actual_power: 0.02, feedback_power: 0 };
  const total = Math.ceil((end - start) / 3000), count = Math.min(maxPoints, total);
  return { table_name: table, profile_version: "g120_sim_v1", requested_range: { start_ms: start, end_ms: end }, downsampled: total > maxPoints, markers_truncated: false, fault_markers: [],
    fields: fields.map((name) => ({ name, unit: SIGNALS[name as keyof typeof SIGNALS]?.unit ?? "" })),
    points: Array.from({ length: count }, (_, i) => {
      const index = i * 120 / count;
      const ms = total <= maxPoints ? start + i * 3000 : Math.floor(start + i / count * (end - start));
      return { id: index, timestamp_ms: ms, time_beijing: new Date(ms).toISOString(), ...Object.fromEntries(fields.map((name) => [name, name === "status" ? index >= 72 ? "FAULT" : "RUNNING" : name === "air_intake_temp" && index >= 30 && index <= 40 ? null : (baseline[name] ?? 1) * (1 + Math.sin(index / 5) * 0.025 + (index === 72 ? 0.25 : 0))])) };
    }) };
}
export function monitorHealth(start = monitorNow - 3600_000, end = monitorNow): Health {
  const starts = Array.from({ length: 12 }, (_, i) => start + (end - start) * i / 12);
  return { status: "ok", requested_range: { start_ms: start, end_ms: end },
    status_breakdown: { RUNNING: { points: 100, confirmed_duration_ms: 3_000_000, duration_ratio: 0.962 }, STOPPED: { points: 2, confirmed_duration_ms: 60_000, duration_ratio: 0.018 }, FAULT: { points: 3, confirmed_duration_ms: 90_000, duration_ratio: 0.02 } },
    fault_summary: { new_trigger_count: 2, latest_confirmed_trigger: { code: "F30002", trigger: stamp(starts[7]), ref: "fault-latest" } }, alarm_summary: { new_trigger_count: 1, latest_confirmed_trigger: { code: "A07910", trigger: stamp(starts[3]), ref: "alarm-latest" } },
    signal_stats: Object.fromEntries([ ["dc_voltage", 556], ["speed_actual", 978], ["current_actual", 1.06], ["motor_temp", 41] ].map(([name, value]) => [name, { unit: SIGNALS[name as keyof typeof SIGNALS].unit, mean: Number(value), min: { value: Number(value) * 0.9 }, max: { value: Number(value) * 1.15 } }])),
    trend_buckets: { bucket_seconds: (end - start) / 12000, labels: starts.map((ms) => new Date(ms).toISOString()), start_ms: starts,
      signals: Object.fromEntries([ ["dc_voltage", 556], ["speed_actual", 978], ["current_actual", 1.06], ["motor_temp", 41] ].map(([name, value]) => [name, { unit: SIGNALS[name as keyof typeof SIGNALS].unit, mean: starts.map((_, i) => Number(value) * (1 + Math.sin(i) * 0.03)), min: starts.map(() => Number(value) * 0.9), max: starts.map(() => Number(value) * 1.15) }])) },
    event_buckets: starts.map((ms, i) => ({ start_ms: ms, label: new Date(ms).toISOString(), fault_triggers: i === 7 ? 2 : 0, alarm_triggers: i === 3 ? 1 : 0 })),
  };
}

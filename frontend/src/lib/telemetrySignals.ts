import type { TelemetryEvent } from "../api/types";

export const MONITOR_DEVICES = ["sim_normal", "sim_f07900_blocked", "sim_f30002_overvoltage", "sim_f07011_overtemp"] as const;
export const MONITOR_WINDOWS = { "15m": 900, "1h": 3600, "6h": 21600, "24h": 86400, "7d": 604800 } as const;
export type MonitorWindow = keyof typeof MONITOR_WINDOWS;
export const SIGNAL_GROUPS = ["电气与母线", "机械与运动", "热态与负载", "控制与状态字"] as const;
export const SIGNALS = {
  dc_voltage: { label: "直流母线电压", unit: "V", group: 0 },
  current_actual: { label: "实际电流", unit: "A", group: 0 },
  field_current: { label: "励磁电流", unit: "A", group: 0 },
  torque_current: { label: "转矩电流", unit: "A", group: 0 },
  feedback_power: { label: "回馈功率", unit: "kW", group: 0 },
  speed_setpoint: { label: "设定转速", unit: "rpm", group: 1 },
  speed_actual: { label: "实际转速", unit: "rpm", group: 1 },
  torque_setpoint: { label: "设定转矩", unit: "N·m", group: 1 },
  torque_actual: { label: "实际转矩", unit: "N·m", group: 1 },
  actual_power: { label: "实际功率", unit: "kW", group: 1 },
  motor_temp: { label: "电机温度", unit: "°C", group: 2 },
  inverter_temp: { label: "变频器温度", unit: "°C", group: 2 },
  inverter_radiator_temp: { label: "散热器温度", unit: "°C", group: 2 },
  air_intake_temp: { label: "进风温度", unit: "°C", group: 2 },
  motor_load_rate: { label: "电机负载率", unit: "%", group: 2 },
  inverter_load_rate: { label: "变频器负载率", unit: "%", group: 2 },
  pulse_frequency: { label: "脉冲频率", unit: "kHz", group: 0, secondary: true },
  motor_power: { label: "电机额定功率", unit: "kW", group: 1, secondary: true },
  control_word: { label: "控制字", unit: "", group: 3, secondary: true },
  status_word: { label: "状态字", unit: "", group: 3, secondary: true },
  system_run_time: { label: "累计运行时长", unit: "s", group: 3, secondary: true },
} as const;
export type SignalName = keyof typeof SIGNALS;
export const SIGNAL_NAMES = Object.keys(SIGNALS) as SignalName[];
export const CHART_SIGNALS = SIGNAL_NAMES.filter((name) => !("secondary" in SIGNALS[name]));
export const PRESETS: Record<string, { label: string; panels: [SignalName[], SignalName[]] }> = {
  core: { label: "综合核心", panels: [["dc_voltage", "speed_actual"], ["current_actual", "motor_temp"]] },
  electrical: { label: "电气母线", panels: [["dc_voltage", "feedback_power"], ["current_actual", "torque_current", "field_current"]] },
  motion: { label: "速度转矩", panels: [["speed_setpoint", "speed_actual"], ["torque_setpoint", "torque_actual", "actual_power"]] },
  thermal: { label: "热态负载", panels: [["motor_temp", "inverter_temp", "inverter_radiator_temp", "air_intake_temp"], ["motor_load_rate", "inverter_load_rate"]] },
};
export const normalizeUnit = (unit: string) => /^(degc|°c)$/i.test(unit) ? "°C" : unit;
export function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
export function signalValue(name: string, value: unknown) {
  return name === "air_intake_temp" && value === -200 ? null : numberValue(value);
}
export function formatNumber(value: unknown, digits = 1) {
  const number = numberValue(value);
  return number === null ? "—" : number.toLocaleString("zh-CN", { maximumFractionDigits: digits });
}
export function formatDuration(seconds: number | null | undefined, long = false): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "—";
  const total = Math.floor(seconds), days = Math.floor(total / 86400), hours = Math.floor(total / 3600), mins = Math.floor(total / 60) % 60;
  if (long) return `${days} 天 ${hours % 24} 小时 ${mins} 分`;
  return hours ? `${hours}h ${mins}m` : mins ? `${mins}m ${total % 60}s` : `${total}s`;
}
export function beijingTime(ms: number | null | undefined, date = false): string {
  if (ms == null || !Number.isFinite(ms)) return "—";
  return new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", ...(date ? { year: "numeric", month: "2-digit", day: "2-digit" } as const : {}), hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).format(ms);
}
export function relativeTime(ms: number | null | undefined, now: number) {
  return ms == null ? "—" : `${formatDuration(Math.max(0, now - ms) / 1000)}前`;
}
export function decodeWord(field: "control_word" | "status_word", value: unknown) {
  if (value === null || value === undefined || value === "" || (typeof value !== "number" && typeof value !== "string")) return "—";
  const n = Number(value);
  if (!Number.isSafeInteger(n) || n < 0 || n > 65535) return "—";
  const hex = `0x${n.toString(16).toUpperCase()}`;
  if (field === "control_word") return `${({ 5247: "运行请求", 5246: "停止请求" } as Record<number, string>)[n] ?? hex} (${n})`;
  const label = ({ 567: "运行", 561: "停止", 616: "故障" } as Record<number, string>)[n & ~128] ?? hex;
  return `${label}${n & 128 ? " · 含警告位" : ""} (${n})`;
}
export const eventStart = (event: TelemetryEvent) => (event.trigger ?? event.code_change_at ?? event.first_observed).timestamp_ms;
export const eventEnd = (event: TelemetryEvent) => (event.clear ?? event.changed_to_at ?? event.last_observed).timestamp_ms;
export const isTrigger = (event: TelemetryEvent) => ["observed_trigger", "code_change"].includes(event.start_boundary);
export const eventFingerprint = (table: string, event: TelemetryEvent) => `${table}:${event.code_field}:${event.code}:${eventStart(event)}`;
export function eventState(event: TelemetryEvent) {
  if (event.end_boundary.startsWith("sampling_gap")) return "断档截断";
  if (event.end_boundary === "invalid_code") return "报码中断";
  if (event.start_boundary === "continued_from_before_window") return "延续自窗口前";
  if (event.end_boundary === "window_open") return "活跃中";
  if (event.end_boundary === "code_change") return "报码切换";
  return "已清除";
}

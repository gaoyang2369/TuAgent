import type { Message, TimeWindow } from "../api/types";
import type { ToolState } from "../components/ToolCallTimeline";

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
/** Display-only compaction; preserve unfamiliar ranges verbatim. */
export function formatBeijingRange(value: string): string {
  const match = value.match(/^\[\s*(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(?:\+08:00)?\s*,\s*(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}(?::\d{2})?)(?:\.\d+)?(?:\+08:00)?\s*[)\]]$/);
  if (!match) return value;
  const [, startDate, startTime, endDate, endTime] = match;
  if (startDate === endDate) return `${startDate} ${startTime} ~ ${endTime}`;
  const end = startDate.slice(0, 4) === endDate.slice(0, 4) ? endDate.slice(5) : endDate;
  return `${startDate} ${startTime.slice(0, 5)} ~ ${end} ${endTime.slice(0, 5)}`;
}
type Data = Record<string, unknown>;
function object(value: unknown): Data {
  if (typeof value === "string") {
    try { value = JSON.parse(value); } catch { return {}; }
  }
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Data : {};
}
function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}
function number(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
function count(value: unknown): number | null {
  const n = number(value);
  return n !== null && n >= 0 && Number.isInteger(n) ? n : null;
}
function short(value: string, length = 180): string {
  const compact = value.replace(/\s+/g, " ").trim();
  return compact.length > length ? `${compact.slice(0, length - 1)}…` : compact;
}
function timeWindow(args: Data): TimeWindow | null {
  const start = number(args.start_ms), end = number(args.end_ms), seconds = number(args.last_seconds);
  if (start !== null && end !== null && start >= 0 && end > start) return { start_ms: start, end_ms: end };
  return seconds !== null && seconds > 0 ? { last_seconds: seconds } : null;
}
export interface SignalStat {
  unit: string | null;
  latest: number | null;
  min: number | null;
  max: number | null;
  mean: number | null;
}
export interface HealthSnapshot {
  tableName: string | null;
  requestedRangeBeijing: string | null;
  statusBreakdown: Record<"RUNNING" | "STOPPED" | "FAULT", {
    points: number | null; confirmedDurationMs: number | null; durationRatio: number | null;
  }>;
  faultNewTriggers: number | null;
  alarmNewTriggers: number | null;
  signalStats: Record<string, SignalStat>;
}
export interface EventSnapshot {
  tableName: string | null;
  codeField: string | null;
  targetCode: string | null;
  newTriggerCount: number | null;
  eventCount: number | null;
  latestTrigger: { code: string | null; timeBeijing: string | null; timestampMs: number | null; ref: string | null } | null;
}
export interface ManualHit {
  code: string | null;
  documentNumber: string | null;
  edition: string | null;
  pdfPage: number | null;
  excerpt: string | null;
}
export interface EvidenceStep {
  id: string;
  runId: string | null;
  turn: number;
  name: string;
  displayName: string;
  state: ToolState["state"];
  durationMs: number | null;
  argumentSummary: string;
  error: string | null;
}
export interface LiveEvidence {
  inferredTelemetry: { tableName: string; window: TimeWindow } | null;
  healthSnapshot: HealthSnapshot | null;
  eventSnapshots: EventSnapshot[];
  manualHits: ManualHit[];
  steps: EvidenceStep[];
}
interface Entry { tool: ToolState; result?: Message; group: string }
const key = (run: string | null, id: string) => JSON.stringify([run, id]);

// seq_no is the persisted ordering contract; input arrays are never mutated.
function entries(messages: Message[], liveTools: ToolState[]): Entry[] {
  const ordered = [...messages].sort((a, b) => a.seq_no - b.seq_no || a.id - b.id);
  const receipts = new Map<string, Message>();
  for (const m of ordered) if (m.role === "tool_result" && m.tool_call_id) receipts.set(key(m.run_id, m.tool_call_id), m);
  const all = new Map<string, Entry>();
  const turns = new Map<string, number>();
  let userRound = 0;
  for (const m of ordered) {
    if (m.role === "user") userRound++;
    const group = m.run_id ?? `user-round:${userRound}`;
    if (m.role === "assistant") {
      const turn = (turns.get(group) ?? 0) + 1;
      turns.set(group, turn);
      for (const call of m.tool_calls_json ?? []) {
        const result = receipts.get(key(m.run_id, call.id));
        all.set(key(m.run_id, call.id), { group, result, tool: { ...call, runId: m.run_id, turn,
          state: result ? result.is_error ? "error" : "success" : "pending",
          summary: result?.content, error_code: result?.error_code } });
      }
    } else if (m.role === "tool_result" && m.tool_call_id && m.tool_name && !all.has(key(m.run_id, m.tool_call_id))) {
      all.set(key(m.run_id, m.tool_call_id), { group, result: m, tool: {
        id: m.tool_call_id, runId: m.run_id, turn: turns.get(group) ?? 1, name: m.tool_name,
        arguments: "{}", state: m.is_error ? "error" : "success", summary: m.content, error_code: m.error_code,
      } });
    }
  }
  for (const tool of liveTools) {
    const id = key(tool.runId, tool.id), prior = all.get(id);
    // Full persisted receipts outrank truncated/stale SSE summaries for the same call.
    all.set(id, { group: prior?.group ?? tool.runId ?? `user-round:${userRound}`, result: prior?.result,
      tool: { ...tool, arguments: Object.keys(object(tool.arguments)).length ? tool.arguments : prior?.tool.arguments ?? tool.arguments,
        state: prior?.result ? prior.tool.state : tool.state } });
  }
  return [...all.values()];
}
function tableName(data: Data, args: Data): string | null {
  return text(data.table_name) ?? text(object(data.source).table_name) ?? text(args.table_name);
}
function health(data: Data, args: Data): HealthSnapshot | null {
  if (!["status_breakdown", "signal_stats", "fault_summary", "alarm_summary"].some((key) => Object.keys(object(data[key])).length)) return null;
  const range = object(data.requested_range);
  const start = text(range.start_beijing), end = text(range.end_beijing);
  const breakdown = object(data.status_breakdown);
  const state = (name: string) => {
    const item = object(breakdown[name]), ratio = number(item.duration_ratio);
    return { points: count(item.points), confirmedDurationMs: count(item.confirmed_duration_ms),
      durationRatio: ratio !== null && ratio >= 0 && ratio <= 1 ? ratio : null };
  };
  const metric = (value: unknown) => number(value) ?? number(object(value).value);
  return {
    tableName: tableName(data, args),
    requestedRangeBeijing: text(data.requested_range_beijing) ?? (start && end ? `[${start}, ${end})` : null),
    statusBreakdown: { RUNNING: state("RUNNING"), STOPPED: state("STOPPED"), FAULT: state("FAULT") },
    faultNewTriggers: count(object(data.fault_summary).new_trigger_count),
    alarmNewTriggers: count(object(data.alarm_summary).new_trigger_count),
    signalStats: Object.fromEntries(Object.entries(object(data.signal_stats)).map(([name, value]) => {
      const item = object(value);
      return [name, { unit: text(item.unit) ?? text(item.canonical_unit), latest: metric(item.latest),
        min: metric(item.min), max: metric(item.max), mean: metric(item.mean) }];
    })),
  };
}
function eventSnapshot(data: Data, args: Data): EventSnapshot | null {
  if (count(data.new_trigger_count) === null && count(data.event_count) === null &&
    !Object.keys(object(data.latest_confirmed_trigger ?? data.latest_trigger)).length) return null;
  const latest = object(data.latest_confirmed_trigger ?? data.latest_trigger);
  const trigger = object(latest.trigger);
  return { tableName: tableName(data, args), codeField: text(data.code_field) ?? text(args.code_field),
    targetCode: text(data.target_code) ?? text(args.target_code),
    newTriggerCount: count(data.new_trigger_count), eventCount: count(data.event_count),
    latestTrigger: Object.keys(latest).length ? { code: text(latest.code), ref: text(latest.ref),
      timeBeijing: text(trigger.time_beijing) ?? text(latest.time_beijing),
      timestampMs: number(trigger.timestamp_ms) ?? number(latest.timestamp_ms) } : null };
}
function manualHits(value: unknown, inherited: Data = {}, depth = 0): ManualHit[] {
  if (depth > 6) return [];
  if (typeof value === "string") {
    try { value = JSON.parse(value); } catch { return []; }
  }
  if (Array.isArray(value)) return value.flatMap((item) => manualHits(item, inherited, depth + 1));
  const data = object(value), ref = object(data.reference ?? data.citation ?? data.metadata);
  const context = { ...inherited, ...data };
  const page = count(ref.pdf_page ?? data.pdf_page);
  const hit: ManualHit = { code: text(data.code) ?? text(inherited.code),
    documentNumber: text(ref.document_number) ?? text(context.document_number),
    edition: text(ref.edition) ?? text(context.edition), pdfPage: page && page > 0 ? page : null,
    excerpt: text(data.excerpt) ?? text(data.quote) ?? text(data.meaning) ?? text(data.text) ?? text(data.title) };
  if (hit.excerpt) hit.excerpt = short(hit.excerpt, 240);
  const own = (hit.documentNumber || hit.pdfPage) && (hit.excerpt || hit.code) ? [hit] : [];
  return [...own, ...["hits", "candidates", "results", "items", "data", "result", "manual_causes"]
    .flatMap((name) => data[name] ? manualHits(data[name], context, depth + 1) : [])];
}
function step(tool: ToolState): EvidenceStep {
  const args = object(tool.arguments);
  const summary = Object.entries(args).slice(0, 5).map(([name, value]) => {
    const label = ({ table_name: "设备", last_seconds: "最近秒数", start_ms: "起始", end_ms: "截止",
      code_field: "字段", signals: "信号", fields: "字段", target_code: "故障码", query: "检索", code: "故障码" } as Record<string, string>)[name] ?? name;
    if (Array.isArray(value)) {
      const preview = value.slice(0, 2).map((item: unknown) => short(typeof item === "object" ? JSON.stringify(item) : String(item), 40)).join(", ");
      return `${label}: ${preview || "无"}${value.length > 2 ? ` 等 ${value.length} 项` : ""}`;
    }
    return `${label}: ${typeof value === "object" ? JSON.stringify(value) : String(value)}`;
  }).join(" · ");
  return { id: tool.id, runId: tool.runId, turn: tool.turn, name: tool.name, displayName: toolDisplayName(tool.name),
    state: tool.state, durationMs: number(tool.duration_ms), argumentSummary: short(summary || tool.arguments || "无参数"),
    error: tool.state === "error" ? short(tool.error_code || tool.summary || "工具执行失败") : null };
}

/** Pure projection: malformed/partial JSON yields missing values, never fabricated zeroes. */
export function extractLiveEvidence(messages: Message[], liveTools: ToolState[]): LiveEvidence {
  const all = entries(messages, liveTools);
  const telemetry = all.filter(({ tool }) => ["summarize_device_health", "find_code_events", "summarize_telemetry",
    "query_telemetry", "get_signal_metadata"].includes(tool.name)).map((entry) => ({ ...entry, args: object(entry.tool.arguments) }));
  let inferredTelemetry: LiveEvidence["inferredTelemetry"] = null;
  for (let index = telemetry.length - 1; index >= 0; index--) {
    const current = telemetry[index], table = text(current.args.table_name);
    if (!table) continue;
    let window = timeWindow(current.args);
    // Borrow the nearest compatible call's window, never another device's window.
    for (let distance = 1; !window && distance < telemetry.length; distance++) {
      for (const neighbor of [telemetry[index - distance], telemetry[index + distance]]) {
        if (!neighbor || neighbor.group !== current.group) continue;
        const source = text(neighbor.args.table_name);
        if (!source || source === table) window = timeWindow(neighbor.args);
        if (window) break;
      }
    }
    inferredTelemetry = { tableName: table, window: window ?? { last_seconds: 3600 } };
    break;
  }
  let healthSnapshot: HealthSnapshot | null = null;
  const eventSnapshots: EventSnapshot[] = [], hits: ManualHit[] = [];
  for (const { tool, result } of [...all].reverse()) {
    if (tool.state !== "success") continue;
    const args = object(tool.arguments);
    const candidates = [result?.details_json, result?.content, tool.summary];
    for (const raw of candidates) {
      const data = object(raw);
      if (tool.name === "summarize_device_health" && !healthSnapshot) {
        const snapshot = health(data, args);
        if (snapshot) { healthSnapshot = snapshot; break; }
      } else if (tool.name === "find_code_events") {
        const snapshot = eventSnapshot(data, args);
        if (snapshot) { eventSnapshots.push(snapshot); break; }
      } else if (["lookup_drive_code", "search_manual"].includes(tool.name)) {
        const extracted = manualHits(raw, args);
        if (extracted.length) { hits.push(...extracted); break; }
      }
    }
  }
  const latestGroup = all.at(-1)?.group;
  const steps = liveTools.length ? liveTools.map((tool) => step(all.find((entry) =>
    entry.tool.id === tool.id && entry.tool.runId === tool.runId)?.tool ?? tool)) :
    all.filter((entry) => entry.group === latestGroup).map(({ tool }) => step(tool));
  return { inferredTelemetry, healthSnapshot, eventSnapshots,
    manualHits: [...new Map(hits.map((hit) => [JSON.stringify(hit), hit])).values()], steps };
}

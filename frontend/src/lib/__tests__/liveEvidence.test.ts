import { describe, expect, it } from "vitest";
import type { Message } from "../../api/types";
import type { ToolState } from "../../components/ToolCallTimeline";
import { message } from "../../test/fixtures";
import { extractLiveEvidence, formatBeijingRange, toolDisplayName } from "../liveEvidence";

function live(name: string, args: unknown = {}, changes: Partial<ToolState> = {}): ToolState {
  return { id: name, name, arguments: JSON.stringify(args), runId: "run-1", turn: 1, state: "success", ...changes };
}
function history(tool: ToolState, details: unknown, changes: Partial<Message> = {}): Message[] {
  return [message({ tool_calls_json: [tool], run_id: tool.runId }), message({ id: 2, seq_no: 2,
    role: "tool_result", tool_call_id: tool.id, tool_name: tool.name, run_id: tool.runId, details_json: details, ...changes })];
}
const health = {
  source: { table_name: "sim_normal" },
  requested_range: { start_beijing: "2026-12-01T08:00:00+08:00", end_beijing: "2026-12-01T09:00:00+08:00" },
  status_breakdown: {
    RUNNING: { points: 10, confirmed_duration_ms: 8000, duration_ratio: 0.8 },
    STOPPED: { points: 2, confirmed_duration_ms: 2000, duration_ratio: 0.2 },
    FAULT: { points: 0, confirmed_duration_ms: 0, duration_ratio: 0 },
  },
  fault_summary: { new_trigger_count: 0 }, alarm_summary: { new_trigger_count: 1 },
  signal_stats: { dc_voltage: { unit: "V", latest: { value: 650 }, min: { value: 600 }, max: { value: 700 }, mean: 640 } },
};

describe("live evidence projection", () => {
  it.each([
    ["[2026-12-01T10:35:26.395+08:00, 2026-12-01T11:35:26.395+08:00)", "2026-12-01 10:35:26 ~ 11:35:26"],
    ["[2026-11-24T14:04:00+08:00, 2026-12-01T14:04:00+08:00)", "2026-11-24 14:04 ~ 12-01 14:04"],
    ["[2026-12-31 23:00, 2027-01-01 01:00)", "2026-12-31 23:00 ~ 2027-01-01 01:00"],
    ["无法解析的区间", "无法解析的区间"],
  ])("formats Beijing ranges without losing the year or guessing unknown input", (value, expected) => {
    expect(formatBeijingRange(value)).toBe(expected);
  });
  it("summarizes signal and field arrays without raw JSON or lost counts", () => {
    const result = extractLiveEvidence([], [live("query_telemetry", {
      signals: ["dc_voltage", "speed_actual", "a", "b", "c", "d", "e", "f"], fields: ["fault_code", "alarm_code"], empty: [],
    })]);
    expect(result.steps[0].argumentSummary).toBe("信号: dc_voltage, speed_actual 等 8 项 · 字段: fault_code, alarm_code · empty: 无");
  });
  it("maps every registered display name and leaves unknown names intact", () => {
    const names = ["load_skill", "get_signal_metadata", "summarize_device_health", "find_code_events", "summarize_telemetry",
      "query_telemetry", "lookup_drive_code", "search_manual", "submit_diagnosis_record"];
    names.forEach((name) => expect(toolDisplayName(name)).not.toBe(name));
    expect(toolDisplayName("unknown")).toBe("unknown");
    expect(toolDisplayName("toString")).toBe("toString");
  });
  it("reads actual health receipt shape and retains zeroes and canonical metrics", () => {
    const result = extractLiveEvidence(history(live("summarize_device_health"), health), []);
    expect(result.healthSnapshot).toMatchObject({ tableName: "sim_normal", faultNewTriggers: 0, alarmNewTriggers: 1,
      statusBreakdown: { RUNNING: { durationRatio: 0.8 }, FAULT: { durationRatio: 0 } },
      signalStats: { dc_voltage: { latest: 650, min: 600, max: 700, mean: 640, unit: "V" } } });
    expect(result.healthSnapshot?.requestedRangeBeijing).toBe("[2026-12-01T08:00:00+08:00, 2026-12-01T09:00:00+08:00)");
  });
  it("falls back to content JSON and selects the latest successful health result", () => {
    const old = history(live("summarize_device_health"), null, { content: JSON.stringify(health) });
    const result = extractLiveEvidence(old, [live("summarize_device_health", {}, { id: "new", summary: JSON.stringify({ ...health, alarm_summary: { new_trigger_count: 3 } }) })]);
    expect(result.healthSnapshot?.alarmNewTriggers).toBe(3);
    expect(extractLiveEvidence(old, [live("summarize_device_health", {}, { id: "failed", state: "error", summary: JSON.stringify(health) })]).healthSnapshot?.alarmNewTriggers).toBe(1);
  });
  it("does not fabricate zeroes from missing data or accept malformed ratios", () => {
    const result = extractLiveEvidence([], [live("summarize_device_health", {}, { summary: JSON.stringify({
      status_breakdown: { RUNNING: { duration_ratio: 8 } }, fault_summary: { new_trigger_count: "2" },
      signal_stats: { current_actual: { latest: null, max: {} } },
    }) })]);
    expect(result.healthSnapshot?.faultNewTriggers).toBeNull();
    expect(result.healthSnapshot?.statusBreakdown.RUNNING.durationRatio).toBeNull();
    expect(result.healthSnapshot?.signalStats.current_actual.latest).toBeNull();
  });
  it("extracts event counts and nested latest confirmed trigger", () => {
    const result = extractLiveEvidence(history(live("find_code_events", { table_name: "sim_fault", target_code: "F30002" }), {
      code_field: "fault_code", event_count: 3, new_trigger_count: 2,
      latest_confirmed_trigger: { code: "F30002", ref: "event/1", trigger: { time_beijing: "08:00", timestamp_ms: 1000 } },
    }), []);
    expect(result.eventSnapshots).toEqual([{ tableName: "sim_fault", targetCode: "F30002", codeField: "fault_code",
      eventCount: 3, newTriggerCount: 2, latestTrigger: { code: "F30002", ref: "event/1", timeBeijing: "08:00", timestampMs: 1000 } }]);
  });
  it("extracts exact lookup, ambiguous candidates, search hits and flat citations", () => {
    const reference = { document_number: "A5E", edition: "04/2018", pdf_page: 12 };
    const tools = [
      live("lookup_drive_code", {}, { id: "a", summary: JSON.stringify({ code: "F30002", meaning: "过压", reference }) }),
      live("lookup_drive_code", {}, { id: "b", summary: JSON.stringify({ code: "F30002", candidates: [{ meaning: "其他版次", reference: { ...reference, edition: "2020" } }] }) }),
      live("search_manual", {}, { id: "c", summary: JSON.stringify({ hits: [{ code: "A07910", excerpt: "告警", reference }] }) }),
      live("search_manual", {}, { id: "d", summary: JSON.stringify([{ code: "F1", quote: "长".repeat(300), ...reference }]) }),
    ];
    const hits = extractLiveEvidence([], tools).manualHits;
    expect(hits).toHaveLength(4);
    expect(hits).toContainEqual({ code: "F30002", documentNumber: "A5E", edition: "2020", pdfPage: 12, excerpt: "其他版次" });
    expect(hits[0].excerpt?.length).toBe(240);
  });
  it("deduplicates manual evidence and ignores malformed references", () => {
    const hit = { code: "F1", document_number: "A5E", pdf_page: 1, quote: "原因" };
    const result = extractLiveEvidence([], [live("search_manual", {}, { summary: JSON.stringify({ hits: [hit, hit, null, "broken", { code: "F2" }] }) })]);
    expect(result.manualHits).toHaveLength(1);
  });
  it("infers newest telemetry args by persisted order, with live tools taking precedence", () => {
    const old = history(live("query_telemetry", { table_name: "old", last_seconds: 10 }), {});
    const next = live("summarize_telemetry", { table_name: "new", start_ms: 0, end_ms: 900 }, { state: "running" });
    expect(extractLiveEvidence([...old].reverse(), [next]).inferredTelemetry).toEqual({ tableName: "new", window: { start_ms: 0, end_ms: 900 } });
    expect(extractLiveEvidence(old, []).inferredTelemetry?.tableName).toBe("old");
  });
  it("borrows the nearest matching window for metadata and defaults without crossing device/run boundaries", () => {
    const prior = live("query_telemetry", { table_name: "sim_normal", last_seconds: 60 });
    const metadata = live("get_signal_metadata", { table_name: "sim_normal" });
    expect(extractLiveEvidence([], [prior, metadata]).inferredTelemetry?.window).toEqual({ last_seconds: 60 });
    expect(extractLiveEvidence([], [prior, { ...metadata, arguments: '{"table_name":"other"}' }]).inferredTelemetry?.window).toEqual({ last_seconds: 3600 });
    expect(extractLiveEvidence([], [prior, { ...metadata, runId: "other-run" }]).inferredTelemetry?.window).toEqual({ last_seconds: 3600 });
  });
  it("rejects invalid windows and ignores non-telemetry sources", () => {
    expect(extractLiveEvidence([], [live("search_manual", { table_name: "fake" })]).inferredTelemetry).toBeNull();
    for (const window of [{ last_seconds: -1 }, { last_seconds: "60" }, { start_ms: 20, end_ms: 10 }, { start_ms: 10 }]) {
      expect(extractLiveEvidence([], [live("query_telemetry", { table_name: "sim", ...window })]).inferredTelemetry?.window).toEqual({ last_seconds: 3600 });
    }
  });
  it("preserves full persisted receipts when SSE summary is truncated and avoids duplicate events", () => {
    const tool = live("find_code_events", { table_name: "sim" });
    const messages = history(tool, { code_field: "alarm_code", event_count: 1, new_trigger_count: 0 });
    const result = extractLiveEvidence(messages, [{ ...tool, duration_ms: 12, summary: '{"code_field":"alarm_' }]);
    expect(result.eventSnapshots).toHaveLength(1);
    expect(result.steps[0]).toMatchObject({ displayName: "检索故障与告警事件", durationMs: 12, state: "success" });
    expect(result.steps[0].argumentSummary).toContain("设备: sim");
  });
  it.each(["", "{", "not JSON", "null", "[]", "42", '{"status_breakdown":'])("defensively degrades malformed/incomplete JSON: %s", (raw) => {
      const tool = live("summarize_device_health", {}, { arguments: raw, summary: raw });
      expect(() => extractLiveEvidence(history(tool, raw), [tool])).not.toThrow();
      expect(extractLiveEvidence([], [tool]).healthSnapshot).toBeNull();
    });
  it("keeps receipts isolated by run and returns only the latest run's history steps", () => {
    const tool = live("query_telemetry", { table_name: "sim" }, { id: "reused" });
    const messages = [...history(tool, {}), ...history({ ...tool, runId: "run-2" }, {}, { is_error: true, error_code: "DENIED" })
      .map((m) => ({ ...m, seq_no: m.seq_no + 2, id: m.id + 2 }))];
    const result = extractLiveEvidence(messages, []);
    expect(result.steps).toHaveLength(1);
    expect(result.steps[0]).toMatchObject({ runId: "run-2", state: "error", error: "DENIED" });
  });
  it("does not mutate input and keeps empty sessions empty", () => {
    const tools = [live("query_telemetry", { table_name: "sim" })];
    const copy = JSON.stringify(tools);
    extractLiveEvidence([], tools);
    expect(JSON.stringify(tools)).toBe(copy);
    expect(extractLiveEvidence([], [])).toEqual({ inferredTelemetry: null, healthSnapshot: null, eventSnapshots: [], manualHits: [], steps: [] });
  });
});

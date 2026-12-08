import { MONITOR_DEVICES } from "../lib/telemetrySignals";
import type { DiagnosisDetail, Message, QuotaOverrides, Role, UserQuotaSummary } from "../api/types";
export const quotaDefaults = { daily_token_limit: 500000, daily_cost_limit_usd: "0", max_concurrent_runs: 2 };
export const defaultOverrides: QuotaOverrides = { daily_token_limit: null, daily_cost_limit_usd: null, max_concurrent_runs: null };
export function quotaFixture(overrides = defaultOverrides, used = 435000): UserQuotaSummary {
  const limit = overrides.daily_token_limit ?? quotaDefaults.daily_token_limit;
  const cost = overrides.daily_cost_limit_usd ?? quotaDefaults.daily_cost_limit_usd;
  return {
    day: new Date().toISOString().slice(0, 10), daily_token_limit: limit, daily_cost_limit_usd: cost,
    max_concurrent_runs: overrides.max_concurrent_runs ?? quotaDefaults.max_concurrent_runs,
    used_tokens: used, remaining_tokens: limit ? Math.max(0, limit - used) : null,
    estimated_cost_usd: "0.125", remaining_cost_usd: Number(cost) ? Math.max(0, Number(cost) - 0.125) : null,
    is_custom: Object.values(overrides).some((value) => value !== null), overrides,
  };
}
export function accessFor(role: Role, devices = [...MONITOR_DEVICES] as string[]) {
  const permissions = ["telemetry:read", "manual:read_global", "agent:query_stats"];
  if (role !== "guest") permissions.push("manual:manage_private", "agent:diagnose", "agent:operational_report", "diagnosis:read_own");
  if (role === "admin") permissions.push("admin:manage", "manual:manage_global");
  return { permissions, allowed_sources: devices, assigned_devices: role === "engineer" ? devices : [] };
}
export const tokens = {
  access_token: "old-access",
  refresh_token: "old-refresh",
  token_type: "bearer" as const,
  expires_in: 1800,
  user: {
    id: "engineer-1",
    username: "engineer",
    display_name: "测试工程师",
    email: "engineer@example.test",
    role: "engineer" as const,
    ...accessFor("engineer"),
    is_active: true,
    last_login_at: null,
  },
};
export const diagnosis: DiagnosisDetail = {
  id: "record-1",
  session_id: "session-1",
  run_id: "run-1",
  subject_type: "fault",
  title: "直流母线过压诊断",
  summary: "遥测显示母线电压过高",
  table_name: "sim_f30002_overvoltage",
  profile_version: "g120_sim_v1",
  primary_code: "F30002",
  requested_range_beijing:
    "[2026-12-01T08:00:00+08:00, 2026-12-01T09:00:00+08:00)",
  coverage_summary: "覆盖率 100%",
  created_at: "2026-12-01T01:00:00Z",
  markdown_report: "# 诊断报告",
  record_json: {
    subject_type: "fault",
    title: "直流母线过压诊断",
    summary: "遥测显示母线电压过高",
    table_name: "sim_f30002_overvoltage",
    profile_version: "g120_sim_v1",
    requested_range_beijing:
      "[2026-12-01T08:00:00+08:00, 2026-12-01T09:00:00+08:00)",
    coverage_summary: "覆盖率 100%",
    events: [
      {
        event_ref: "event-1",
        code: "F30002",
        code_field: "fault_code",
        trigger_beijing: "2026-12-01T08:50:00+08:00",
        new_trigger_count: 1,
        note: "确认过压触发",
      },
    ],
    telemetry_claims: [
      {
        ref: "point-1",
        field: "dc_voltage",
        value: 850,
        unit: "V",
        time_beijing: "2026-12-01T08:50:00+08:00",
        note: "超出正常范围",
      },
    ],
    manual_causes: [
      {
        code: "F30002",
        document_number: "A5E03379753",
        edition: "04/2018",
        pdf_page: 317,
        applicability_status: "matches_supplied_scope",
        quote: "The DC link voltage is too high.",
        assessment: "与当前遥测相符",
      },
    ],
    pending_checks: ["核实制动电阻"],
    limitations: ["需要现场确认接线"],
  },
};
export function message(changes: Partial<Message>): Message {
  return {
    id: 1,
    seq_no: 1,
    run_id: "run-1",
    role: "assistant",
    content: "",
    tool_calls_json: null,
    tool_call_id: null,
    tool_name: null,
    is_error: false,
    error_code: null,
    details_json: null,
    created_at: "2026-12-01T00:00:00Z",
    ...changes,
  };
}

export type Role = "guest" | "engineer" | "admin";
export interface DeviceAccess {
  permissions: string[];
  allowed_sources: string[];
  assigned_devices: string[];
}
export interface ManagedUser extends User {
  assigned_devices: string[];
  quota: UserQuotaSummary;
}
type Usd = string | number;
export interface QuotaDefaults {
  daily_token_limit: number;
  daily_cost_limit_usd: Usd;
  max_concurrent_runs: number;
}
export type QuotaOverrides = { [K in keyof QuotaDefaults]: QuotaDefaults[K] | null };
export type QuotaPatch = Partial<QuotaOverrides>;
export interface QuotaStatus extends QuotaDefaults {
  day: string;
  used_tokens: number;
  estimated_cost_usd: Usd;
  remaining_tokens: number | null;
  remaining_cost_usd: Usd | null;
}
export interface UserQuotaSummary extends QuotaStatus {
  is_custom: boolean;
  overrides: QuotaOverrides;
}
export interface UserPage extends Page<ManagedUser> {
  quota_defaults: QuotaDefaults;
}
export interface DailyUsageSummary {
  day: string;
  items: {
    user_id: string;
    username: string;
    display_name: string;
    model_name: string;
    runs: number;
    failed_runs: number;
    error_rate: number;
    input_tokens: number;
    output_tokens: number;
    total_tokens: number;
    estimated_cost_usd: Usd;
  }[];
}
export interface User {
  id: string;
  username: string;
  email: string;
  display_name: string;
  role: Role;
  is_active: boolean;
  last_login_at: string | null;
}
export interface Profile extends User, DeviceAccess {
  stats: {
    session_count: number;
    diagnosis_record_count: number;
    private_manual_count: number;
  };
}
export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: "bearer";
  expires_in: number;
  user: User;
}
export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}
export type Scope = "all" | "global" | "private";
export type WindowMode = "last_seconds" | "range" | "none";
export interface Session {
  id: string;
  title: string;
  default_source: string | null;
  default_window_mode: WindowMode;
  default_last_seconds: number | null;
  default_start_ms: number | null;
  default_end_ms: number | null;
  manual_scope: Scope;
  model_name: string | null;
  message_count: number;
  total_tokens: number;
  last_message_at: string | null;
  created_at: string;
  updated_at: string;
}
export type SessionChanges = Partial<
  Pick<
    Session,
    | "title"
    | "default_source"
    | "default_window_mode"
    | "default_last_seconds"
    | "default_start_ms"
    | "default_end_ms"
    | "manual_scope"
    | "model_name"
  >
>;
export interface ToolCall {
  id: string;
  name: string;
  arguments: string;
}
export interface Message {
  id: number;
  seq_no: number;
  run_id: string | null;
  role: string;
  content: string;
  tool_calls_json: ToolCall[] | null;
  tool_call_id: string | null;
  tool_name: string | null;
  is_error: boolean;
  error_code: string | null;
  details_json: unknown;
  created_at: string;
}
export interface HistoryPage extends Session {
  messages: Message[];
  older_cursor: string | null;
  latest_cursor: string | null;
  replaced: boolean;
}
export interface SessionDetail extends Session {
  messages: Message[];
  diagnosis_records: DiagnosisSummary[];
}
export type Subject =
  | "fault"
  | "alarm"
  | "anomaly"
  | "normal"
  | "insufficient_evidence";
export interface ManualCitation {
  code: string;
  document_number: string;
  edition: string;
  pdf_page: number;
  applicability_status:
    | "candidate_only"
    | "matches_supplied_scope"
    | "document_scope_only";
  quote: string;
  assessment: string;
}
export interface DiagnosisRecord {
  subject_type: Subject;
  title: string;
  summary: string;
  table_name: string;
  profile_version: string;
  requested_range_beijing: string;
  coverage_summary: string;
  events: {
    event_ref: string;
    code: string;
    code_field: string;
    trigger_beijing: string | null;
    new_trigger_count: number | null;
    note: string;
  }[];
  telemetry_claims: {
    ref: string;
    field: string;
    value: number | string;
    unit: string;
    time_beijing: string;
    note: string;
    metric?: string | null;
  }[];
  manual_causes: ManualCitation[];
  pending_checks: string[];
  limitations: string[];
}
export interface DiagnosisSummary {
  id: string;
  session_id: string;
  run_id: string;
  subject_type: Subject;
  title: string;
  summary: string;
  table_name: string;
  profile_version: string;
  primary_code: string | null;
  requested_range_beijing: string;
  coverage_summary: string;
  created_at: string;
}
export interface DiagnosisDetail extends DiagnosisSummary {
  record_json: DiagnosisRecord;
  markdown_report: string | null;
}
export interface Usage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}
export interface Span {
  start: number | null;
  end: number | null;
  duration_ms: number;
  status: string;
  error_code: string | null;
  usage: {
    prompt_tokens: number;
    completion_tokens: number;
    total_tokens: number;
  } | null;
}
export interface ToolSpan extends Span {
  tool_call_id: string;
  name: string;
}
export interface TurnSpan extends Span {
  turn: number;
  tools: ToolSpan[];
}
export interface RunSpan extends Span {
  run_id: string;
  turns: TurnSpan[];
}
export interface Trace extends Usage {
  run_id: string;
  session_id: string;
  model_name: string;
  status: string;
  error_code: string | null;
  turns_count: number;
  tool_calls_count: number;
  duration_ms: number;
  started_at: string;
  finished_at: string | null;
}
export interface TraceDetail extends Trace {
  spans_json: RunSpan | RunSpan[] | null;
}
export interface Source {
  table_name: string;
  device_id: string;
  display_name: string;
  model_series: string;
  description: string;
  profile_version: string;
}
export interface PlanStep {
  id: string;
  title: string;
  status: "pending" | "in_progress" | "done" | "skipped" | "failed";
  detail?: string | null;
}
export interface AnalysisPlan {
  goal: string;
  steps: PlanStep[];
}
export interface Signal {
  field_name: string;
  description: string;
  canonical_unit: string;
  scale_factor: number;
  offset_value: number;
}
export interface TimeWindow {
  start_ms?: number;
  end_ms?: number;
  last_seconds?: number;
}
export interface Series {
  table_name: string;
  profile_version: string;
  requested_range: { start_ms: number; end_ms: number };
  fields: { name: string; unit: string }[];
  downsampled: boolean;
  points: ({ id: number; timestamp_ms: number; time_beijing: string } & Record<
    string,
    number | string | null
  >)[];
  fault_markers: {
    code: string;
    code_field: string;
    timestamp_ms: number;
    time_beijing: string;
  }[];
  markers_truncated: boolean;
}
export interface Health {
  status: string;
  status_breakdown: Record<
    "RUNNING" | "STOPPED" | "FAULT",
    {
      points: number;
      confirmed_duration_ms: number;
      duration_ratio: number | null;
    }
  >;
  fault_summary: HealthEventSummary;
  alarm_summary: HealthEventSummary;
  requested_range?: { start_ms: number; end_ms: number };
  signal_stats?: Record<string, { unit: string; mean: number | null; min: { value: number } | null; max: { value: number } | null }>;
  trend_buckets?: {
    bucket_seconds: number;
    labels: string[];
    start_ms: number[];
    signals: Record<string, { unit: string; mean: (number | null)[]; min: (number | null)[]; max: (number | null)[] }>;
  };
  event_buckets?: EventBucket[];
}
export type CodeField = "fault_code" | "alarm_code";
export interface SampleTime { id: number; timestamp_ms: number; time_beijing: string }
export interface HealthEventSummary {
  new_trigger_count: number;
  latest_confirmed_trigger?: { code: string; trigger: SampleTime; ref: string } | null;
}
export interface TelemetryEvent {
  ref: string;
  code: string;
  code_field: CodeField;
  start_boundary: string;
  end_boundary: string;
  first_observed: SampleTime;
  last_observed: SampleTime;
  trigger: SampleTime | null;
  clear: SampleTime | null;
  code_change_at?: SampleTime;
  changed_to_at?: SampleTime;
  confirmed_duration_in_window_ms: number;
  observed_trigger_to_clear_ms?: number | null;
}
export interface EventReport {
  event_count: number;
  new_trigger_count: number;
  events: Omit<TelemetryEvent, "code_field">[];
  events_truncated: boolean;
}
export interface TelemetryEvents {
  table_name: string;
  code_field: CodeField | "all";
  requested_range: { start_ms: number; end_ms: number };
  events: TelemetryEvent[];
  fault_events?: EventReport;
  alarm_events?: EventReport;
  events_truncated: boolean;
}
export interface EventBucket { label: string; start_ms: number; fault_triggers: number; alarm_triggers: number }
export interface TelemetrySnapshot {
  table_name: string;
  device_id: string;
  display_name: string;
  model_series: string;
  online_status: "online" | "delayed" | "offline";
  lag_seconds: number | null;
  latest_timestamp_ms: number | null;
  latest_time_beijing: string | null;
  status: string | null;
  fault_code: string | null;
  alarm_code: string | null;
  active_fault: string | null;
  active_alarm: string | null;
  signals: Record<string, number | string | null>;
  recent_summary: {
    fault_trigger_count: number; alarm_trigger_count: number;
    latest_fault: { code: string; timestamp_ms: number; time_beijing: string } | null;
    latest_alarm: { code: string; timestamp_ms: number; time_beijing: string } | null;
  };
}
export interface TelemetryOverview {
  read_at_ms: number;
  read_at_beijing: string;
  summary_window_seconds: number;
  items: TelemetrySnapshot[];
}
export interface Job {
  id: string;
  manual_id: string;
  job_type: string;
  status: string;
  progress_pct: number;
  log_summary: string | null;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}
export interface ResolvedManual extends Pick<Manual, "id" | "file_name" | "document_number" | "edition" | "language" | "scope" | "status"> {
  source: "manual" | "baseline";
  matched_by: "metadata" | "sha256" | "baseline";
  file_path: string;
  canonical_document_number: string;
  canonical_edition: string;
}
export interface ManualInspectResult {
  sha256: string;
  page_count: number | null;
  matches_baseline: boolean;
  duplicate_scopes: Manual["scope"][];
  detected: Pick<Manual, "document_number" | "edition" | "language" | "device_series" | "control_units" | "firmware_versions">;
}
export interface Manual {
  id: string;
  owner_id: string;
  scope: "global" | "private";
  file_name: string;
  file_size_bytes: number;
  sha256: string;
  document_number: string;
  edition: string;
  device_series: string;
  language: string;
  control_units: string[];
  firmware_versions: string[];
  page_start: number | null;
  page_end: number | null;
  status: "pending" | "indexing" | "ready" | "failed";
  indexed_entries_count: number;
  has_vectors: boolean;
  error_message: string | null;
  created_at: string;
  latest_job: Job | null;
}
export interface Overview {
  user_count: number;
  session_count: number;
  diagnosis_count: number;
  manual_count: number;
  last_7_days: {
    run_count: number;
    total_tokens: number;
    daily: {
      date: string;
      run_count: number;
      total_tokens: number;
      avg_duration_ms: number | null;
    }[];
  };
}

import type { AnalysisPlan, Message, PlanStep } from "../api/types";
import type { ToolState } from "./toolState";
import { toolDisplayName } from "./liveEvidence";

export interface RunProcess extends AnalysisPlan {
  runId: string;
  tools: ToolState[];
  notes: string[];
  status: "running" | "completed" | "interrupted";
  durationMs?: number;
}
export interface ConversationView {
  messages: { message: Message; processId?: string }[];
  processes: RunProcess[];
  timeline: { message?: Message; processId?: string; interrupted?: RunProcess }[];
}

const toolErrors: Record<string, string> = {
  query_timeout: "数据查询超时，可尝试缩短时间窗",
  evidence_mismatch: "证据核验未通过",
  window_row_limit: "时间窗数据量过大，请缩短时段",
  read_error: "遥测数据读取异常",
  invalid_cursor: "分页游标失效，需重新查询",
  stale_cursor: "分页游标失效，需重新查询",
  invalid_arguments: "参数校验未通过",
  timeout: "查询超时",
  tool_timeout: "查询超时",
  cancelled: "已停止执行",
  tool_reported_error: "工具执行未完成",
};

export function toolErrorText(code?: string | null, summary = "", details?: unknown): string {
  let receipt: unknown;
  try { receipt = JSON.parse(summary); } catch { /* Plain text or truncated SSE receipt. */ }
  for (const value of [details, receipt]) {
    if (!value || typeof value !== "object") continue;
    const status = "status" in value && typeof value.status === "string" ? value.status.toLowerCase() : "";
    if (status && Object.hasOwn(toolErrors, status) && !["read_error", "tool_reported_error"].includes(status)) return toolErrors[status];
    const message = "message" in value && typeof value.message === "string" ? value.message : "";
    if (/timed out|\b3024\b/i.test(message || summary)) return toolErrors.query_timeout;
    if (status === "read_error") return toolErrors.read_error;
  }
  if (/timed out|\b3024\b/i.test(summary)) return toolErrors.query_timeout;
  const key = code?.toLowerCase() ?? "";
  return Object.hasOwn(toolErrors, key) ? toolErrors[key] : "执行未完成，请重试";
}

export function processLabel(process: RunProcess): string {
  const done = process.steps.filter((step) => step.status === "done" || step.status === "skipped").length;
  const failed = process.steps.filter((step) => step.status === "failed").length;
  if (failed) return `已完成 ${done}/${process.steps.length} 步分析（${failed} 项异常）· 查看过程`;
  return `${process.status === "completed" && done > 0 ? `已完成 ${done}` : `共 ${process.steps.length}`} 步分析 · 查看过程`;
}

/** Hold short tool narration while letting substantive answers stream. */
export function visibleAnswer(text: string, settled: boolean): string {
  return settled || text.length >= 160 || /^(?:#{1,6}\s|最终结论[：:]|结论[：:])/.test(text.trimStart()) ||
    (text.length >= 24 && !/^(?:我(?:先|将|会)|先|接下来|正在|让我|需要先)/.test(text.trimStart())) ? text : "";
}

export function readPlan(value: unknown): AnalysisPlan | undefined {
  if (!value || typeof value !== "object") return;
  const plan = value as AnalysisPlan;
  if (typeof plan.goal !== "string" || !plan.goal.trim() || plan.goal.length > 160 ||
    !Array.isArray(plan.steps) || !plan.steps.length || plan.steps.length > 8) return;
  const ids = new Set<string>();
  for (const step of plan.steps) {
    if (!step || typeof step.id !== "string" || !step.id || step.id.length > 32 || ids.has(step.id) ||
      typeof step.title !== "string" || !step.title.trim() || step.title.length > 64 ||
      !["pending", "in_progress", "done", "skipped", "failed"].includes(step.status) ||
      (step.detail != null && (typeof step.detail !== "string" || step.detail.length > 200))) return;
    ids.add(step.id);
  }
  return { goal: plan.goal, steps: plan.steps.map((step) => ({ ...step })) };
}

function receiptPlan(message: Message): AnalysisPlan | undefined {
  if (message.is_error) return;
  const candidates: unknown[] = [message.details_json];
  try { candidates.push(JSON.parse(message.content)); } catch { /* Incomplete legacy receipt. */ }
  for (const value of candidates) {
    if (value && typeof value === "object" && "status" in value && value.status === "ok") {
      const plan = readPlan(value);
      if (plan) return plan;
    }
  }
}

export function runProcess(runId: string, goal: string, tools: ToolState[], notes: string[],
  status: RunProcess["status"], plan?: AnalysisPlan, durationMs?: number): RunProcess {
  const states: Record<ToolState["state"], PlanStep["status"]> = {
    pending: "pending", running: "in_progress", success: "done", error: "failed",
  };
  const visibleTools = tools.filter((tool) => tool.name !== "update_plan");
  const fallback: { tool: ToolState; index: number }[] = [];
  visibleTools.forEach((tool, index) => {
    const failed = tool.state === "success" ? fallback.findIndex((item) => item.tool.name === tool.name && item.tool.state === "error") : -1;
    if (failed >= 0) {
      fallback[failed] = { tool, index };
      for (let i = fallback.length - 1; i > failed; i--) {
        if (fallback[i].tool.name === tool.name && fallback[i].tool.state === "error") fallback.splice(i, 1);
      }
    } else fallback.push({ tool, index });
  });
  const steps = (plan?.steps ?? fallback.map(({ tool, index }) => ({
    id: `${tool.turn}:${tool.id}:${index}`, title: toolDisplayName(tool.name), status: states[tool.state],
    detail: tool.state === "error" ? toolErrorText(tool.error_code, tool.summary, tool.details) : undefined,
  }))).map((step) => ({ ...step, status: status === "completed" && step.status === "in_progress" ? "done" as const : step.status }));
  return { runId, goal: plan?.goal ?? goal, steps, tools: visibleTools, notes, status, durationMs };
}

/** Sequential pairing also handles reused call IDs in later turns and legacy null run IDs. */
export function conversationView(messages: Message[]): ConversationView {
  const view: ConversationView = { messages: [], processes: [], timeline: [] };
  const ordered = [...messages].sort((a, b) => a.seq_no - b.seq_no || a.id - b.id).filter((m) => m.role !== "system");
  const markers: { anchor: Message; interrupted: RunProcess }[] = [];
  const groups = new Map<string, { messages: Message[]; goal: string }>();
  let goal = "分析设备问题", legacyId = "legacy:0";
  for (const [index, message] of ordered.entries()) {
    if (message.role === "user") {
      goal = message.content;
      legacyId = `legacy:${message.id}`;
      view.messages.push({ message });
      if (!ordered[index + 1] || ordered[index + 1].role === "user") {
        markers.push({ anchor: message, interrupted: runProcess(message.run_id ?? legacyId, goal, [], [], "interrupted") });
      }
      continue;
    }
    const id = message.run_id ?? legacyId;
    if (!groups.has(id)) groups.set(id, { messages: [], goal });
    groups.get(id)!.messages.push(message);
  }
  for (const [id, group] of groups) {
    const tools: ToolState[] = [], notes: string[] = [];
    let plan: AnalysisPlan | undefined, final: Message | undefined, turn = 0;
    for (const message of group.messages) {
      if (message.role === "assistant") {
        turn++;
        if (message.tool_calls_json?.length) {
          final = undefined;
          if (message.content) notes.push(message.content);
          tools.push(...message.tool_calls_json.map((call) => ({ ...call, turn, runId: id, state: "pending" as const })));
        } else if (message.content.trim()) final = message;
      } else if (message.role === "tool_result") {
        const tool = [...tools].reverse().find((call) => call.id === message.tool_call_id && call.state === "pending");
        if (!tool) continue;
        tool.state = message.is_error ? "error" : "success";
        tool.summary = message.content;
        tool.details = message.details_json;
        tool.error_code = message.error_code;
        if (tool.name === "update_plan") plan = receiptPlan(message) ?? plan;
      }
    }
    const process = runProcess(id, group.goal, tools, notes, final ? "completed" : "interrupted", plan);
    view.processes.push(process);
    if (final) view.messages.push({ message: final, processId: id });
    else markers.push({ anchor: group.messages.at(-1)!, interrupted: process });
  }
  // Preserve original order; seq_no is authoritative even if IDs are non-contiguous.
  view.messages.sort((a, b) => a.message.seq_no - b.message.seq_no || a.message.id - b.message.id);
  view.timeline = [...view.messages.map((entry) => ({ anchor: entry.message, entry })),
    ...markers.map(({ anchor, interrupted }) => ({ anchor, entry: { interrupted } }))]
    .sort((a, b) => a.anchor.seq_no - b.anchor.seq_no || a.anchor.id - b.anchor.id)
    .map(({ entry }) => entry);
  return view;
}

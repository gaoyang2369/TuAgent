import type { AnalysisPlan, Message, PlanStep } from "../api/types";
import type { ToolState } from "../components/ToolCallTimeline";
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
  return { runId, goal: plan?.goal ?? goal, steps: plan?.steps ?? tools.map((tool, index) => ({
    id: `${tool.turn}:${tool.id}:${index}`, title: toolDisplayName(tool.name), status: states[tool.state],
    detail: tool.error_code ? `执行失败（${tool.error_code}）` : undefined,
  })), tools, notes, status, durationMs };
}

/** Sequential pairing also handles reused call IDs in later turns and legacy null run IDs. */
export function conversationView(messages: Message[]): ConversationView {
  const view: ConversationView = { messages: [], processes: [] };
  const groups = new Map<string, { messages: Message[]; goal: string }>();
  let goal = "分析设备问题", legacyId = "legacy:0";
  for (const message of messages) {
    if (message.role === "system") continue;
    if (message.role === "user") {
      goal = message.content;
      legacyId = `legacy:${message.id}`;
      view.messages.push({ message });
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
        tool.error_code = message.error_code;
        if (tool.name === "update_plan") plan = receiptPlan(message) ?? plan;
      }
    }
    view.processes.push(runProcess(id, group.goal, tools, notes, final ? "completed" : "interrupted", plan));
    if (final) view.messages.push({ message: final, processId: id });
  }
  // Preserve original order; seq_no is authoritative even if IDs are non-contiguous.
  view.messages.sort((a, b) => a.message.seq_no - b.message.seq_no || messages.indexOf(a.message) - messages.indexOf(b.message));
  return view;
}

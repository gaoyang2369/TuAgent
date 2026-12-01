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

export function toolErrorText(code?: string | null): string {
  return ({ invalid_arguments: "参数校验未通过", tool_reported_error: "数据核验未通过",
    timeout: "查询超时", tool_timeout: "查询超时", cancelled: "已停止执行" } as Record<string, string>)[code?.toLowerCase() ?? ""]
    ?? "执行未完成，请重试";
}

export function processLabel(process: RunProcess): string {
  const done = process.steps.filter((step) => step.status === "done" || step.status === "skipped").length;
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
    detail: tool.error_code ? toolErrorText(tool.error_code) : undefined,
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

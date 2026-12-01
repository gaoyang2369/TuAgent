import { useId, useState } from "react";
import { toolDisplayName } from "../lib/liveEvidence";
import { CheckCircle2, CircleAlert, LoaderCircle, Wrench } from "lucide-react";
import type { Message, ToolCall } from "../api/types";
export interface ToolState extends ToolCall {
  turn: number;
  runId: string | null;
  state: "pending" | "running" | "success" | "error";
  duration_ms?: number;
  summary?: string;
  error_code?: string | null;
}
export function historyTools(messages: Message[]): ToolState[] {
  const turns = new Map<string | null, number>();
  return messages.flatMap((message) => {
    if (message.role !== "assistant") return [];
    const turn = (turns.get(message.run_id) || 0) + 1;
    turns.set(message.run_id, turn);
    if (!message.tool_calls_json?.length) return [];
    return message.tool_calls_json.map((call) => {
      const result = messages.find(
        (m) =>
          m.role === "tool_result" &&
          m.tool_call_id === call.id &&
          m.run_id === message.run_id,
      );
      return {
        ...call,
        turn,
        runId: message.run_id,
        state: result
          ? result.is_error
            ? ("error" as const)
            : ("success" as const)
          : ("pending" as const),
        summary: result?.content,
        error_code: result?.error_code,
      };
    });
  });
}
function pretty(value: string) {
  try {
    return JSON.stringify(JSON.parse(value), null, 2);
  } catch {
    return value;
  }
}
export default function ToolCallTimeline({ tools }: { tools: ToolState[] }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  if (!tools.length) return null;
  const active = tools.some((tool) => tool.state === "running" || tool.state === "pending");
  const completed = tools.filter((tool) => tool.state === "success" || tool.state === "error").length;
  const duration = tools.reduce((total, tool) => total + (tool.duration_ms ?? 0), 0);
  const hasDuration = tools.some((tool) => tool.duration_ms !== undefined);
  return (
    <div className="tool-timeline">
      <button type="button" className="step-group-toggle" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <span className={`step-dot ${active ? "running" : tools.some((tool) => tool.state === "error") ? "error" : "success"}`} />
        {active ? `正在检查 · ${completed}/${tools.length} 步` : `已完成 ${tools.length} 步检查`}
        {hasDuration && <span className="tabular-nums"> · {(duration / 1000).toFixed(1)}s</span>} <span aria-hidden="true">{open ? "▴" : "▾"}</span>
      </button>
      <div id={id} className={`step-group-body ${open ? "is-open" : ""}`} inert={!open}><div>
      {tools.map((tool) => (
        <details
          className={`tool-card ${tool.state}`}
          key={`${tool.runId}:${tool.id}`}
        >
          <summary>
            {tool.state === "running" ? (
              <LoaderCircle size={16} className="spin" />
            ) : tool.state === "error" ? (
              <CircleAlert size={16} />
            ) : tool.state === "success" ? (
              <CheckCircle2 size={16} />
            ) : (
              <Wrench size={16} />
            )}
            <span className="tool-name"><strong>{toolDisplayName(tool.name)}</strong><code>{tool.name}</code></span>
            <small>T{tool.turn}</small>
            <span>
              {
                {
                  pending: "待执行",
                  running: "运行中",
                  success: "成功",
                  error: "失败",
                }[tool.state]
              }
            </span>
            {tool.duration_ms !== undefined && (
              <small>{tool.duration_ms.toFixed(1)} ms</small>
            )}
          </summary>
          <div className="tool-detail">
            <h4>调用参数</h4>
            <pre>{pretty(tool.arguments)}</pre>
            <h4>返回摘要</h4>
            <pre>{tool.summary || "等待工具回执…"}</pre>
            {tool.error_code && <code>{tool.error_code}</code>}
            {tool.duration_ms === undefined && tool.state !== "pending" && (
              <small>历史消息未保存耗时，可在 Trace 中查看。</small>
            )}
          </div>
        </details>
      ))}
      </div></div>
    </div>
  );
}

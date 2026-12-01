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
  if (!tools.length) return null;
  return (
    <div className="tool-timeline">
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
            <span className="tool-name">{tool.name}</span>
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
    </div>
  );
}

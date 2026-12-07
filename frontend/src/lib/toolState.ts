import type { ToolCall } from "../api/types";

export interface ToolState extends ToolCall {
  turn: number;
  runId: string | null;
  state: "pending" | "running" | "success" | "error";
  duration_ms?: number;
  summary?: string;
  details?: unknown;
  error_code?: string | null;
}

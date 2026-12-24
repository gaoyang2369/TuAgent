import { request } from "./client";
import type { AnalysisPlan, DiagnosisRecord, ToolCall, Usage } from "./types";
interface Base {
  run_id: string;
  sequence?: number;
}
interface Payloads {
  run_start: Base & { session_id: string; started_at: string; replayed?: boolean };
  turn_start: Base & { turn: number };
  text_delta: Base & { turn: number; delta: string };
  assistant_tool_calls: Base & { turn: number; tool_calls: ToolCall[] };
  plan_update: Base & AnalysisPlan & { turn: number };
  tool_start: Base & { turn: number; tool_call_id: string; tool_name: string };
  tool_end: Base & {
    turn: number;
    tool_call_id: string;
    tool_name: string;
    duration_ms: number;
    is_error: boolean;
    error_code: string | null;
    summary: string;
  };
  turn_end: Base & { turn: number; usage: Usage | null };
  diagnosis_record: Base & { record_id: string; record: DiagnosisRecord };
  run_end: Base & {
    status: string;
    error_code: string | null;
    duration_ms: number;
    usage: Usage | null;
    can_continue: boolean;
  };
  error: Base & { code: string; message: string };
}
export type RunEvent = {
  [K in keyof Payloads]: { event: K; data: Payloads[K] };
}[keyof Payloads];
const events = new Set([
  "run_start",
  "turn_start",
  "text_delta",
  "assistant_tool_calls",
  "plan_update",
  "tool_start",
  "tool_end",
  "turn_end",
  "diagnosis_record",
  "run_end",
  "error",
]);
export function createSseParser(onEvent: (event: RunEvent) => void) {
  let buffer = "",
    name = "",
    data: string[] = [];
  const line = (value: string) => {
    if (!value) {
      const eventName = name;
      const payload = data.join("\n");
      name = "";
      data = [];
      if (payload && events.has(eventName)) {
        let parsed: unknown;
        try { parsed = JSON.parse(payload); } catch { return; }
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed))
          onEvent({ event: eventName, data: parsed } as RunEvent);
      }
      return;
    }
    if (value.startsWith(":")) return;
    const colon = value.indexOf(":");
    const field = colon < 0 ? value : value.slice(0, colon);
    const content = colon < 0 ? "" : value.slice(colon + 1).replace(/^ /, "");
    if (field === "event") name = content;
    if (field === "data") data.push(content);
  };
  return (chunk: string, done = false) => {
    buffer += chunk;
    let index = buffer.indexOf("\n");
    while (index >= 0) {
      line(buffer.slice(0, index).replace(/\r$/, ""));
      buffer = buffer.slice(index + 1);
      index = buffer.indexOf("\n");
    }
    if (done) {
      if (buffer) line(buffer.replace(/\r$/, ""));
      line("");
      buffer = "";
    }
  };
}
export async function consumeSse(
  response: Response,
  onEvent: (event: RunEvent) => void,
  signal?: AbortSignal,
) {
  if (
    !response.body ||
    !response.headers.get("Content-Type")?.includes("text/event-stream")
  )
    throw new Error("服务未返回 SSE 事件流");
  const reader = response.body.getReader(),
    decoder = new TextDecoder(),
    parse = createSseParser(onEvent);
  const cancel = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener("abort", cancel, { once: true });
  try {
    signal?.throwIfAborted();
    while (true) {
      const { value, done } = await reader.read();
      signal?.throwIfAborted();
      if (done) break;
      parse(decoder.decode(value, { stream: true }));
    }
    parse(decoder.decode(), true);
  } finally {
    signal?.removeEventListener("abort", cancel);
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
export async function streamRun(
  sessionId: string,
  prompt: string | null,
  onEvent: (event: RunEvent) => void,
  signal: AbortSignal,
  key: string,
) {
  const response = await request(
    `/sessions/${sessionId}/${prompt === null ? "continue" : "runs"}`,
    {
      method: "POST",
      headers: { "Idempotency-Key": key },
      body: prompt === null ? undefined : JSON.stringify({ prompt }),
      signal,
    },
  );
  await consumeSse(response, onEvent, signal);
}

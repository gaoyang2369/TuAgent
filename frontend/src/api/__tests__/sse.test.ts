import { describe, expect, it } from "vitest";
import { consumeSse, createSseParser, type RunEvent } from "../sse";
describe("SSE transport", () => {
  it("parses a complete lifecycle across every character boundary, CRLF and multiline data; ignores heartbeat", () => {
    const expected = [
      "run_start",
      "turn_start",
      "assistant_tool_calls",
      "tool_start",
      "tool_end",
      "turn_end",
      "text_delta",
      "diagnosis_record",
      "run_end",
      "error",
    ];
    const frames = expected
      .map(
        (name, i) =>
          `event: ${name}\r\ndata: {"run_id":"r",\r\ndata: "sequence":${i},"delta":"中文"}\r\n\r\n`,
      )
      .join("event: ping\ndata: {}\n\n: keepalive\n\n");
    const parsed: RunEvent[] = [],
      push = createSseParser((event) => parsed.push(event));
    for (const char of frames) push(char);
    push("", true);
    expect(parsed.map((event) => event.event)).toEqual(expected);
    expect(parsed[6].data).toMatchObject({ delta: "中文", sequence: 6 });
    expect(parsed[9].event).toBe("error");
  });
  it("decodes split UTF-8 bytes and dispatches error payload", async () => {
    const bytes = new TextEncoder().encode(
      'event: text_delta\ndata: {"delta":"电压"}\n\nevent: error\ndata: {"code":"PROVIDER_ERROR","message":"模型超时"}\n\n',
    );
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
        controller.close();
      },
    });
    const parsed: RunEvent[] = [];
    await consumeSse(
      new Response(stream, {
        headers: { "Content-Type": "text/event-stream" },
      }),
      (e) => parsed.push(e),
    );
    expect(parsed[0].data).toMatchObject({ delta: "电压" });
    expect(parsed[1].data).toMatchObject({
      code: "PROVIDER_ERROR",
      message: "模型超时",
    });
  });
  it("cancels a stalled reader promptly when aborted", async () => {
    let cancelled = false;
    const stream = new ReadableStream<Uint8Array>({
        cancel() {
          cancelled = true;
        },
      }),
      abort = new AbortController();
    const result = consumeSse(
      new Response(stream, {
        headers: { "Content-Type": "text/event-stream" },
      }),
      () => {},
      abort.signal,
    );
    abort.abort();
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    expect(cancelled).toBe(true);
  });
  it("ignores malformed frames without losing later plan updates and rejects non-SSE responses", async () => {
    const received: RunEvent[] = [];
    const parse = createSseParser((event) => received.push(event));
    parse('event: text_delta\ndata: invalid\n\nevent: run_end\ndata: null\n\n');
    parse('event: plan_update\ndata: {"run_id":"r","turn":1,"goal":"检查设备","steps":[]}\n\n');
    parse('event: run_end\ndata: {"run_id":"r","status":"completed"}\n\n');
    expect(received.map((event) => event.event)).toEqual(["plan_update", "run_end"]);
    await expect(consumeSse(new Response("{}"), () => {})).rejects.toThrow(
      "SSE",
    );
  });
});

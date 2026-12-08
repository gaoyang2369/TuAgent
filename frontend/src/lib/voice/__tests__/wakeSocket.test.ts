import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { voiceApi } from "../../../api/voice";
import { WakeSocketClient } from "../wakeSocket";

class Socket {
  static OPEN = 1;
  readyState = 1;
  bufferedAmount = 0;
  send = vi.fn();
  close = vi.fn();
  onmessage?: (e: { data: string }) => void;
  onclose?: (e: { code: number }) => void;
  constructor(public url: URL) { sockets.push(this); }
  message(type: string, keyword?: string) { this.onmessage?.({ data: JSON.stringify({ type, keyword }) }); }
}
const sockets: Socket[] = [];
const wake = vi.fn(), fallback = vi.fn(), ready = vi.fn();
let client: WakeSocketClient;
beforeEach(() => {
  sockets.length = 0;
  vi.useFakeTimers();
  vi.stubGlobal("WebSocket", Socket);
  vi.spyOn(voiceApi, "wakeTicket").mockResolvedValue({ ticket: "single-use" });
  client = new WakeSocketClient(wake, fallback, ready);
});
afterEach(() => { client.close(); vi.unstubAllGlobals(); vi.useRealTimers(); });

it("waits for ready, streams PCM and resets after wake", async () => {
  await client.connect();
  const socket = sockets[0];
  expect(socket.url.href).toMatch(/^ws:\/\/.*\/api\/v1\/voice\/wake\/ws\?ticket=single-use$/);
  const frame = new ArrayBuffer(3200);
  client.send(frame); expect(socket.send).not.toHaveBeenCalled();
  socket.message("ready"); client.send(frame);
  expect(socket.send).toHaveBeenCalledWith(frame);
  socket.message("wake", "你好小图"); expect(wake).toHaveBeenCalledWith("你好小图");
  client.reset(); expect(socket.send).toHaveBeenLastCalledWith('{"type":"reset"}');
});

it("renews the ticket on each of three backoffs and downgrades once", async () => {
  await client.connect();
  for (const [i, ms] of [500, 1000, 2000].entries()) {
    sockets[i].onclose?.({ code: 1006 });
    await vi.advanceTimersByTimeAsync(ms - 1); expect(sockets).toHaveLength(i + 1);
    await vi.advanceTimersByTimeAsync(1);
  }
  sockets[3].onclose?.({ code: 1006 });
  await vi.advanceTimersByTimeAsync(20000);
  expect(voiceApi.wakeTicket).toHaveBeenCalledTimes(4);
  expect(fallback).toHaveBeenCalledOnce();
});

it("abandons a late ticket after teardown", async () => {
  const connecting = client.connect();
  client.close(); await connecting;
  expect(sockets).toHaveLength(0);
  expect(fallback).not.toHaveBeenCalled();
});

import { API_BASE } from "../../api/client";
import { voiceApi } from "../../api/voice";

export class WakeSocketClient {
  private socket?: WebSocket;
  private attempt?: AbortController;
  private timer?: ReturnType<typeof setTimeout>;
  private retries = 0;
  private ready = false;
  private closed = false;

  constructor(private onWake: (keyword: string) => void, private fallback: () => void,
    private onReady: (ready: boolean) => void) {}

  async connect() {
    if (this.closed) return;
    const attempt = this.attempt = new AbortController();
    const disconnected = (replaced = false) => {
      if (this.attempt !== attempt || this.closed) return;
      this.detach();
      this.onReady(false);
      if (replaced || this.retries >= 3) {
        this.closed = true;
        this.fallback();
      } else {
        const delay = 500 * 2 ** this.retries++;
        this.timer = setTimeout(() => void this.connect(), delay);
      }
    };
    this.timer = setTimeout(disconnected, 10000);
    try {
      const { ticket } = await voiceApi.wakeTicket(attempt.signal);
      if (attempt.signal.aborted) return;
      const url = new URL(API_BASE + "/voice/wake/ws", window.location.href);
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      url.searchParams.set("ticket", ticket);
      const socket = this.socket = new WebSocket(url);
      socket.onclose = (event) => disconnected(event.code === 4409);
      socket.onerror = () => disconnected();
      socket.onmessage = ({ data }) => {
        if (typeof data !== "string" || attempt.signal.aborted) return;
        try {
          const message = JSON.parse(data);
          if (message?.type === "ready") {
            clearTimeout(this.timer);
            this.ready = true;
            this.onReady(true);
          } else if (this.ready && message?.type === "wake" && typeof message.keyword === "string") {
            this.onWake(message.keyword);
          }
        } catch { /* Ignore malformed control frames. */ }
      };
    } catch { disconnected(); }
  }

  send(frame: ArrayBuffer) {
    if (this.ready && this.socket?.readyState === WebSocket.OPEN && this.socket.bufferedAmount < 65536)
      this.socket.send(frame);
  }

  reset() {
    if (this.ready && this.socket?.readyState === WebSocket.OPEN)
      this.socket.send(JSON.stringify({ type: "reset" }));
  }

  private detach() {
    this.ready = false;
    clearTimeout(this.timer);
    this.attempt?.abort();
    this.attempt = undefined;
    if (this.socket) {
      this.socket.onclose = this.socket.onmessage = this.socket.onerror = null;
      this.socket.close();
      this.socket = undefined;
    }
  }

  close() {
    this.closed = true;
    this.detach();
  }
}

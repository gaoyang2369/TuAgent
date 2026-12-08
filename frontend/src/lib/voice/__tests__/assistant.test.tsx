import { renderHook, act } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../../../api/client";
import { voiceApi } from "../../../api/voice";
import { VoiceAssistant, type VoiceActions } from "../assistant";
import { useVoiceAssistant } from "../useVoiceAssistant";
import { chime } from "../chime";
import { openWakeDetector, wakeQuestion } from "../wakeWord";

vi.mock("../chime", () => ({ chime: vi.fn() }));
vi.mock("../wakeWord", async (original) => ({
  ...await original<typeof import("../wakeWord")>(), openWakeDetector: vi.fn(),
}));

const track = { stop: vi.fn() };
const stream = { getTracks: () => [track] };
const getMedia = vi.fn();
let port: { onmessage?: (ev: { data: Float32Array }) => void; close: () => void };
const states: string[] = [];
let assistant: VoiceAssistant;
const question = vi.fn<VoiceActions["question"]>();
function frame(loud: boolean) {
  port.onmessage?.({ data: new Float32Array(1024).fill(loud ? 0.15 : 0) });
}
async function utterance() {
  for (let i = 0; i < 6; ++i) frame(true);
  for (let i = 0; i < 18; ++i) frame(false);
  await vi.advanceTimersByTimeAsync(0);
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("isSecureContext", true);
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: getMedia.mockResolvedValue(stream) } });
  vi.stubGlobal("AudioContext", class {
    sampleRate = 16000;
    audioWorklet = { addModule: vi.fn() };
    resume = vi.fn(); close = vi.fn(async () => {});
    createMediaStreamSource() { return { connect: vi.fn(), disconnect: vi.fn() }; }
  });
  vi.stubGlobal("AudioWorkletNode", class {
    port = port = { close: vi.fn() };
    connect = vi.fn(); disconnect = vi.fn();
  });
  vi.spyOn(voiceApi, "config").mockResolvedValue({ enabled: true, asr_available: true, tts_mode: "disabled", wake_words: ["你好小图"], max_audio_bytes: 100000 });
  vi.spyOn(voiceApi, "transcribe").mockResolvedValue({ text: "" });
  vi.mocked(openWakeDetector).mockResolvedValue(undefined);
  states.length = 0;
  assistant = new VoiceAssistant((v) => states.push(v.state), () => ({ question }));
});
afterEach(() => { assistant.close(); vi.useRealTimers(); vi.unstubAllGlobals(); });

it.each([false, true])("shows pending ASR and explains an empty manual transcript (standby=%s)", async (standby) => {
  await assistant.open(standby ? "standby" : "listen");
  if (standby) assistant.shortcut();
  let finish!: (response: { text: string }) => void;
  vi.mocked(voiceApi.transcribe).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  frame(true); frame(true);
  expect(assistant.view.level).toBeGreaterThan(0);
  assistant.finishRecording();
  expect(assistant.view).toMatchObject({ state: "RECOGNIZING", level: 0 });
  assistant.shortcut();
  await vi.advanceTimersByTimeAsync(9000);
  expect(assistant.view.state).toBe("RECOGNIZING");
  finish({ text: "  " });
  await vi.advanceTimersByTimeAsync(0);
  expect(assistant.view).toMatchObject({ state: "STANDBY",
    error: "未识别到有效语音，请检查麦克风输入或靠近麦克风重试" });
  expect(question).not.toHaveBeenCalled();
});

it("explains a manual recording without any audio frames", async () => {
  await assistant.open("listen");
  assistant.finishRecording();
  expect(assistant.view.state).toBe("STANDBY");
  expect(assistant.view.error).toContain("请检查麦克风输入");
  expect(voiceApi.transcribe).not.toHaveBeenCalled();
});

it("ignores a late manual transcription after closing and reopening standby", async () => {
  let finish!: (response: { text: string }) => void;
  const asr = vi.mocked(voiceApi.transcribe).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  await assistant.open("listen");
  frame(true); assistant.finishRecording();
  assistant.close();
  expect(asr.mock.calls[0][1]?.aborted).toBe(true);
  await assistant.open();
  finish({ text: "过期问题" });
  await vi.advanceTimersByTimeAsync(0);
  expect(assistant.view).toMatchObject({ state: "STANDBY", caption: "", error: "" });
  expect(question).not.toHaveBeenCalled();
});

it("shows only the latest standby miss for three seconds without waking", async () => {
  await assistant.open();
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "车间背景" }).mockResolvedValueOnce({ text: "设备正常" });
  await utterance();
  expect(states).not.toContain("RECOGNIZING");
  expect(assistant.view).toMatchObject({ state: "STANDBY", caption: "已听到「车间背景」，未命中唤醒词" });
  await vi.advanceTimersByTimeAsync(2000);
  await utterance();
  await vi.advanceTimersByTimeAsync(2999);
  expect(assistant.view.caption).toBe("已听到「设备正常」，未命中唤醒词");
  await vi.advanceTimersByTimeAsync(1);
  expect(assistant.view).toMatchObject({ state: "STANDBY", caption: "" });
  expect(chime).not.toHaveBeenCalled();
  expect(question).not.toHaveBeenCalled();
});

it("returns to standby immediately after submission and requires another wake phrase", async () => {
  question.mockImplementationOnce(() => new Promise<void>(() => {}));
  await assistant.open();
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好小图，查电压" })
    .mockResolvedValueOnce({ text: "昨天呢" }).mockResolvedValueOnce({ text: "小图，查转速" });
  await utterance();
  expect(question).toHaveBeenCalledWith("查电压");
  expect(assistant.view.state).toBe("STANDBY");
  await vi.advanceTimersByTimeAsync(1500); await utterance();
  expect(question).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1500); await utterance();
  expect(question).toHaveBeenLastCalledWith("查转速");
});

it("probes WASM for server_asr and only uploads a local keyword match", async () => {
  const detect = vi.fn().mockResolvedValueOnce("").mockResolvedValueOnce("你好小图");
  vi.mocked(openWakeDetector).mockResolvedValue({ detect });
  await assistant.open();
  expect(assistant.view.wakeMode).toBe("local_wasm");
  await utterance();
  expect(voiceApi.transcribe).not.toHaveBeenCalled();
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好小图，状态如何" });
  await utterance();
  expect(question).toHaveBeenCalledWith("状态如何");
  expect(assistant.view.state).toBe("STANDBY");
});

it("cancels pending recognition from the overlay and discards its late result", async () => {
  let finish!: (value: { text: string }) => void;
  await assistant.open("listen");
  const asr = vi.mocked(voiceApi.transcribe).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  frame(true); assistant.finishRecording(); assistant.cancelRecording();
  expect(assistant.view.state).toBe("STANDBY");
  expect(asr.mock.calls[0][1].aborted).toBe(true);
  finish({ text: "迟到的指令" });
  await vi.advanceTimersByTimeAsync(0);
  expect(question).not.toHaveBeenCalled();
});

it("releases a permission grant arriving after route unmount", async () => {
  let grant!: (value: typeof stream) => void;
  getMedia.mockImplementationOnce(() => new Promise((r) => { grant = r; }));
  const hook = renderHook(() => useVoiceAssistant({ question }));
  act(() => { void hook.result.current.assistant.open(); });
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  hook.unmount(); grant(stream); await vi.advanceTimersByTimeAsync(0);
  expect(track.stop).toHaveBeenCalledOnce();
});

it("shows actionable permission and HTTPS errors and supports retry", async () => {
  vi.stubGlobal("isSecureContext", false);
  await assistant.open("listen");
  expect(assistant.view.error).toContain("HTTPS");
  vi.stubGlobal("isSecureContext", true);
  getMedia.mockRejectedValueOnce(new DOMException("denied", "NotAllowedError"));
  await assistant.open("listen"); expect(assistant.view.error).toContain("麦克风权限被拒绝");
  await assistant.open("listen"); expect(assistant.view.state).toBe("LISTENING");
  assistant.close(); expect(track.stop).toHaveBeenCalledOnce();
});

it.each(["VOICE_ASR_TIMEOUT", "RATE_LIMITED", "network", "empty"])("keeps the microphone armed after %s and accepts the next wake phrase", async (code) => {
  await assistant.open();
  const asr = vi.mocked(voiceApi.transcribe);
  if (code === "empty") asr.mockResolvedValueOnce({ text: "" });
  else asr.mockRejectedValueOnce(code === "network" ? new TypeError("Failed to fetch") : new ApiError(code === "RATE_LIMITED" ? 429 : 504, code, "请稍后再试"));
  await utterance();
  expect(assistant.view.state).toBe("STANDBY");
  expect(assistant.view.error).toBe("");
  await vi.advanceTimersByTimeAsync(1500);
  expect(track.stop).not.toHaveBeenCalled();
  asr.mockResolvedValueOnce({ text: "嗯，请问你好小兔，查询转速" });
  await utterance();
  expect(assistant.view.error).toBe("");
  expect(question).toHaveBeenCalledWith("查询转速");
});

it.each(["VOICE_ASR_AUTH_FAILED","VOICE_ASR_QUOTA_EXHAUSTED","VOICE_ASR_UNAVAILABLE"])("closes standby on %s", async (code) => {
  await assistant.open();
  vi.mocked(voiceApi.transcribe).mockRejectedValueOnce(new ApiError(502, code, "请检查语音配置"));
  await utterance();
  expect(assistant.view.state).toBe("OFF");
  expect(assistant.view.error).toBe("请检查语音配置");
  expect(track.stop).toHaveBeenCalledOnce();
});

it("uses only aliases for configured wake words and preserves the original question", () => {
  for (const alias of ["你好小涂","你好小兔","你好小途"])
    expect(wakeQuestion("呃，啊 " + alias + "，查 F30002？", ["你好小图"])).toBe("查 F30002？");
  for (const alias of ["小涂小涂","小图助手"])
    expect(wakeQuestion("请问，" + alias, ["小图小图"])).toBe("");
  expect(wakeQuestion("请问助理，查电压", ["请问助理"])).toBe("查电压");
  expect(wakeQuestion("请介绍你好小涂。", ["你好小图"])).toBeNull();
  expect(wakeQuestion("小图助手", ["你好小图"])).toBeNull();
  expect(wakeQuestion("啊小土你好，查电压", ["自定义"], { 自定义: ["小土你好"] })).toBe("查电压");
});

it.each(["", "。？！", "…嗯。", "啊", "哦", "呃", "唉"])("silently filters standby noise %j and throttles fallback uploads", async (text) => {
  await assistant.open();
  vi.mocked(voiceApi.transcribe).mockResolvedValue({ text });
  await utterance(); await utterance();
  expect(voiceApi.transcribe).toHaveBeenCalledTimes(1);
  expect(assistant.view).toMatchObject({ state: "STANDBY", error: "", caption: "" });
  expect(question).not.toHaveBeenCalled();
});

it.each(["取消。", "算了", "没事了！", "超时"])("returns quietly after wake and %s", async (reply) => {
  await assistant.open();
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好小图" });
  await utterance();
  expect(assistant.view).toMatchObject({ state: "LISTENING", wakePulse: 1 });
  if (reply === "超时") await vi.advanceTimersByTimeAsync(8000);
  else {
    vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: reply });
    await utterance();
  }
  expect(assistant.view).toMatchObject({ state: "STANDBY", caption: "", error: "" });
  expect(question).not.toHaveBeenCalled();
});

it("matches wake aliases and prefers the whole repeated wake phrase", () => {
  for (const prefix of ["你好小头", "你好小土", "你好小杜", "小图", "小图，小图"])
    expect(wakeQuestion(prefix + "，查电压", ["你好小图", "小图小图"])).toBe("查电压");
});

it("skips WASM and downgrades failed WS tickets to the paced ASR standby", async () => {
  const cfg = await voiceApi.config(new AbortController().signal);
  vi.mocked(voiceApi.config).mockResolvedValue({ ...cfg, kws_mode: "server_ws" });
  const tickets = vi.spyOn(voiceApi, "wakeTicket").mockRejectedValue(new Error("offline"));
  await assistant.open();
  expect(openWakeDetector).not.toHaveBeenCalled();
  expect(assistant.view.wakeMode).toBe("server_ws");
  await utterance(); expect(voiceApi.transcribe).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(3500);
  expect(tickets).toHaveBeenCalledTimes(4);
  expect(assistant.view).toMatchObject({ state: "STANDBY", wakeMode: "server_asr", error: "" });
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好小图" });
  await utterance();
  expect(assistant.view.state).toBe("LISTENING");
});

it("strips residual WS wake words, rearms on a bare keyword and only submits the command", async () => {
  const cfg = await voiceApi.config(new AbortController().signal);
  vi.mocked(voiceApi.config).mockResolvedValue({ ...cfg, kws_mode: "server_ws" });
  vi.spyOn(voiceApi, "wakeTicket").mockResolvedValue({ ticket: "test" });
  let receive!: (e: { data: string }) => void;
  vi.stubGlobal("WebSocket", class {
    set onmessage(handler: typeof receive) { receive = handler; }
    close = vi.fn(); send = vi.fn();
  });
  await assistant.open(); await vi.advanceTimersByTimeAsync(0);
  receive({ data: '{"type":"ready"}' });
  receive({ data: '{"type":"wake","keyword":"你好小图"}' });
  expect(assistant.view.state).toBe("LISTENING");
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好，小图。" })
    .mockResolvedValueOnce({ text: "你好小图，查母线电压" });
  await utterance();
  expect(assistant.view.state).toBe("LISTENING");
  expect(question).not.toHaveBeenCalled();
  await utterance();
  expect(assistant.view.state).toBe("STANDBY");
  expect(question).toHaveBeenCalledExactlyOnceWith("查母线电压");
  expect(chime).toHaveBeenCalledOnce();
});

it("Alt+V can record before WASM discovery finishes and ignores a stale discovery after close", async () => {
  let loaded!: (detector: { detect: () => Promise<string> }) => void;
  vi.mocked(openWakeDetector).mockImplementationOnce(() => new Promise(resolve => { loaded = resolve; }));
  assistant.shortcut();
  await vi.advanceTimersByTimeAsync(0);
  expect(assistant.view.state).toBe("LISTENING");
  assistant.close(); await assistant.open();
  const detect = vi.fn().mockResolvedValue("");
  loaded({ detect }); await vi.advanceTimersByTimeAsync(0);
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好小图" });
  await utterance();
  expect(detect).not.toHaveBeenCalled();
  expect(assistant.view.state).toBe("LISTENING");
});

it("submits a transferred question even if the workspace cannot reopen the microphone", async () => {
  getMedia.mockRejectedValueOnce(new DOMException("denied", "NotAllowedError"));
  assistant.resumeHandoff("检查电压", "motor_1");
  expect(question).toHaveBeenCalledExactlyOnceWith("检查电压", "motor_1");
  await vi.advanceTimersByTimeAsync(0);
  expect(assistant.view.state).toBe("OFF");
  expect(assistant.view.error).toContain("麦克风权限被拒绝");
});

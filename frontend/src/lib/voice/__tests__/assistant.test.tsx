import { renderHook, act } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../../../api/client";
import { voiceApi } from "../../../api/voice";
import { VoiceAssistant, type VoiceActions } from "../assistant";
import { useVoiceAssistant } from "../useVoiceAssistant";
import { chime, playAnswer } from "../player";
import { openWakeDetector, wakeQuestion } from "../wakeWord";
import { speechText } from "../speechText";

vi.mock("../player", () => ({ chime: vi.fn(), playAnswer: vi.fn() }));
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
const interrupt = vi.fn();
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
  vi.spyOn(voiceApi, "config").mockResolvedValue({ enabled: true, asr_available: true, tts_mode: "browser", wake_words: ["你好小图"], max_audio_bytes: 100000 });
  vi.spyOn(voiceApi, "transcribe").mockResolvedValue({ text: "" });
  vi.mocked(openWakeDetector).mockResolvedValue(undefined);
  question.mockResolvedValue("本次回答");
  interrupt.mockReturnValue(false);
  states.length = 0;
  assistant = new VoiceAssistant((v) => states.push(v.state), () => ({ question, interrupt }));
});
afterEach(() => { assistant.close(); vi.useRealTimers(); vi.unstubAllGlobals(); });

it.each([false, true])("shows pending ASR and explains an empty manual transcript (standby=%s)", async (standby) => {
  await assistant.open(standby);
  if (standby) assistant.record();
  let finish!: (response: { text: string }) => void;
  vi.mocked(voiceApi.transcribe).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  frame(true); frame(true);
  expect(assistant.view.level).toBeGreaterThan(0);
  assistant.finishRecording();
  expect(assistant.view).toMatchObject({ state: "RECOGNIZING", level: 0 });
  assistant.record();
  await vi.advanceTimersByTimeAsync(9000);
  expect(assistant.view.state).toBe("RECOGNIZING");
  finish({ text: "  " });
  await vi.advanceTimersByTimeAsync(0);
  expect(assistant.view).toMatchObject({ state: standby ? "STANDBY" : "OFF",
    error: "未识别到有效语音，请检查麦克风输入或靠近麦克风重试" });
  expect(question).not.toHaveBeenCalled();
});

it("explains a manual recording without any audio frames", async () => {
  await assistant.open(false);
  assistant.finishRecording();
  expect(assistant.view.state).toBe("OFF");
  expect(assistant.view.error).toContain("请检查麦克风输入");
  expect(voiceApi.transcribe).not.toHaveBeenCalled();
});

it("ignores a late manual transcription after closing and reopening standby", async () => {
  let finish!: (response: { text: string }) => void;
  const asr = vi.mocked(voiceApi.transcribe).mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
  await assistant.open(false);
  frame(true); assistant.finishRecording();
  assistant.close();
  expect(asr.mock.calls[0][1]?.aborted).toBe(true);
  await assistant.open(true);
  finish({ text: "过期问题" });
  await vi.advanceTimersByTimeAsync(0);
  expect(assistant.view).toMatchObject({ state: "STANDBY", caption: "", error: "" });
  expect(question).not.toHaveBeenCalled();
});

it("keeps analysis interruptible during ASR and ignores its result after the answer completes", async () => {
  let finishRun!: (answer: string) => void;
  let finishAsr!: (response: { text: string }) => void;
  await assistant.open(true);
  const run = assistant.run(() => new Promise((resolve) => { finishRun = resolve; }));
  vi.mocked(voiceApi.transcribe).mockImplementationOnce(() => new Promise((resolve) => { finishAsr = resolve; }));
  await utterance();
  expect(assistant.view.state).toBe("RECOGNIZING_STOP");
  assistant.record();
  expect(interrupt).toHaveBeenCalledOnce();
  finishRun("完成"); await run;
  finishAsr({ text: "停止" }); await vi.advanceTimersByTimeAsync(0);
  expect(interrupt).toHaveBeenCalledOnce();
  expect(assistant.view.state).toBe("FOLLOW_UP");
});

it("shows only the latest standby miss for three seconds without waking", async () => {
  await assistant.open(true);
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

it("keeps the accepted question caption when an earlier miss would expire", async () => {
  await assistant.open(true);
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "背景" }).mockResolvedValueOnce({ text: "你好小图，查电压" });
  await utterance();
  await vi.advanceTimersByTimeAsync(1500);
  await utterance();
  await vi.advanceTimersByTimeAsync(3000);
  expect(assistant.view.caption).toBe("查电压");
});

it("wakes and listens, speaks only the answer, suppresses echo for 350 ms, and times out follow-up", async () => {
  await assistant.open(true);
  expect(getMedia).toHaveBeenCalledWith({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好小图" }).mockResolvedValueOnce({ text: "查母线电压" });
  await utterance();
  expect(chime).toHaveBeenCalledOnce();
  expect(assistant.view.state).toBe("LISTENING");
  let end!: () => void;
  vi.mocked(playAnswer).mockImplementationOnce(() => new Promise((r) => { end = r; }));
  await utterance();
  expect(states).toContain("THINKING");
  expect(assistant.view.state).toBe("SPEAKING");
  expect(question).toHaveBeenCalledWith("查母线电压", true);
  await utterance();
  end(); await vi.advanceTimersByTimeAsync(349);
  await utterance();
  expect(voiceApi.transcribe).toHaveBeenCalledTimes(2);
  await vi.advanceTimersByTimeAsync(8001);
  expect(assistant.view.state).toBe("STANDBY");
});

it("submits a joined wake phrase and permits follow-up without a prefix after stopping speech", async () => {
  await assistant.open(true);
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好，小图，查一下 F30002" }).mockResolvedValueOnce({ text: "昨天呢" });
  vi.mocked(playAnswer).mockImplementationOnce((_c, _t, _m, signal) => new Promise((r) => signal.addEventListener("abort", () => r())));
  await utterance();
  expect(question).toHaveBeenCalledWith("查一下 F30002", true);
  assistant.stopSpeaking();
  expect(assistant.view.state).toBe("FOLLOW_UP");
  await vi.advanceTimersByTimeAsync(350);
  await utterance();
  expect(question).toHaveBeenLastCalledWith("昨天呢", true);
});

it("filters unrelated local clips and accepts only a local stop command while speaking", async () => {
  const detect = vi.fn().mockResolvedValueOnce("").mockResolvedValueOnce("你好小图").mockResolvedValueOnce("停止播报");
  vi.mocked(openWakeDetector).mockResolvedValue({ detect });
  await assistant.open(true); await utterance();
  expect(voiceApi.transcribe).not.toHaveBeenCalled();
  vi.mocked(voiceApi.transcribe).mockResolvedValue({ text: "你好小图，状态如何" });
  vi.mocked(playAnswer).mockImplementationOnce((_c, _t, _m, signal) => new Promise((r) => signal.addEventListener("abort", () => r())));
  await utterance(); await utterance();
  expect(assistant.view.state).toBe("FOLLOW_UP");
  expect(voiceApi.transcribe).toHaveBeenCalledOnce();
});

it("routes a spoken stop to the running session and ignores an answer after close", async () => {
  let done!: (answer: string) => void;
  question.mockImplementationOnce(() => new Promise((r) => { done = r; }));
  await assistant.open(false);
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "查设备" }).mockResolvedValueOnce({ text: "停止" });
  interrupt.mockReturnValue(true);
  await utterance();
  assistant.finishRecording();
  await vi.advanceTimersByTimeAsync(0);
  await utterance();
  expect(interrupt).toHaveBeenCalledOnce();
  assistant.close(); done("过期回答"); await vi.advanceTimersByTimeAsync(0);
  expect(playAnswer).not.toHaveBeenCalled();
});

it("releases a permission grant arriving after route unmount", async () => {
  let grant!: (value: typeof stream) => void;
  getMedia.mockImplementationOnce(() => new Promise((r) => { grant = r; }));
  const hook = renderHook(() => useVoiceAssistant({ question }));
  act(() => { void hook.result.current.assistant.open(true); });
  await act(async () => { await vi.advanceTimersByTimeAsync(0); });
  hook.unmount(); grant(stream); await vi.advanceTimersByTimeAsync(0);
  expect(track.stop).toHaveBeenCalledOnce();
});

it("shows actionable permission and HTTPS errors and supports retry", async () => {
  vi.stubGlobal("isSecureContext", false);
  await assistant.open(false);
  expect(assistant.view.error).toContain("HTTPS");
  vi.stubGlobal("isSecureContext", true);
  getMedia.mockRejectedValueOnce(new DOMException("denied", "NotAllowedError"));
  await assistant.open(false); expect(assistant.view.error).toContain("麦克风权限被拒绝");
  await assistant.open(false); expect(assistant.view.state).toBe("LISTENING");
  assistant.close(); expect(track.stop).toHaveBeenCalledOnce();
});

it("cleans visual Markdown, truncates long reports and matches wake words only at the beginning", () => {
  expect(wakeQuestion("请介绍你好小图", ["你好小图"])).toBeNull();
  expect(speechText("# **结论**\n~~~chart\n{}\n~~~\n|A|B|\n|---|---|\n|1|2|\n[手册](https://doc) <b>正常</b>")).toBe("结论 详细数据表已显示在屏幕上。 手册 正常");
  expect(speechText("项 | 值\n--- | ---\n电压 | 800")).toBe("详细数据表已显示在屏幕上。");
  const spoken = speechText("# 报告\n## 综合健康结论\n存在过压。" + "详细数据。".repeat(300));
  expect(spoken).toMatch(/^存在过压。.*详细分析与图表已展示在屏幕上。$/);
  expect(spoken.length).toBeLessThanOrEqual(260);
});

it.each(["VOICE_ASR_TIMEOUT", "RATE_LIMITED", "network", "empty"])("keeps the microphone armed after %s and accepts the next wake phrase", async (code) => {
  await assistant.open(true);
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
  expect(question).toHaveBeenCalledWith("查询转速", true);
});

it.each(["VOICE_ASR_AUTH_FAILED","VOICE_ASR_QUOTA_EXHAUSTED","VOICE_ASR_UNAVAILABLE"])("closes standby on %s", async (code) => {
  await assistant.open(true);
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
  await assistant.open(true);
  vi.mocked(voiceApi.transcribe).mockResolvedValue({ text });
  await utterance(); await utterance();
  expect(voiceApi.transcribe).toHaveBeenCalledTimes(1);
  expect(assistant.view).toMatchObject({ state: "STANDBY", error: "", caption: "" });
  expect(question).not.toHaveBeenCalled();
});

it.each(["取消。", "算了", "没事了！", "超时"])("returns quietly after wake and %s", async (reply) => {
  await assistant.open(true);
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

it("uses WASM first and downgrades failed WS tickets to the paced ASR standby", async () => {
  const cfg = await voiceApi.config(new AbortController().signal);
  vi.mocked(voiceApi.config).mockResolvedValue({ ...cfg, kws_mode: "server_ws" });
  const tickets = vi.spyOn(voiceApi, "wakeTicket").mockRejectedValue(new Error("offline"));
  vi.mocked(openWakeDetector).mockResolvedValueOnce({ detect: vi.fn() });
  await assistant.open(true);
  expect(assistant.view.wakeMode).toBe("local_wasm");
  expect(tickets).not.toHaveBeenCalled();
  assistant.close();
  await assistant.open(true);
  expect(assistant.view.wakeMode).toBe("server_ws");
  await utterance(); expect(voiceApi.transcribe).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(3500);
  expect(tickets).toHaveBeenCalledTimes(4);
  expect(assistant.view).toMatchObject({ state: "STANDBY", wakeMode: "server_asr", error: "" });
  vi.mocked(voiceApi.transcribe).mockResolvedValueOnce({ text: "你好小图" });
  await utterance();
  expect(assistant.view.state).toBe("LISTENING");
});

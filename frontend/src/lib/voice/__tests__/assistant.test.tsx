import { renderHook, act } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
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
  frame(true); frame(true);
  for (let i = 0; i < 12; ++i) frame(false);
  await vi.advanceTimersByTimeAsync(0);
}
beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("isSecureContext", true);
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: getMedia.mockResolvedValue(stream) } });
  vi.stubGlobal("AudioContext", class {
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
  await utterance(); await utterance();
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

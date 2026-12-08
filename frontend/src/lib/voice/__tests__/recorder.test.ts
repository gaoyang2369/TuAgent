import { afterEach, expect, it, vi } from "vitest";
import { VoiceCapture, resampleTo16k } from "../recorder";

afterEach(() => vi.unstubAllGlobals());

async function microphone(rate: number, limit = 16000 * 4) {
  let port!: { onmessage: (message: { data: Float32Array }) => void; close: () => void };
  vi.stubGlobal("AudioWorkletNode", class {
    port = port = { onmessage: vi.fn(), close: vi.fn() };
    connect = vi.fn(); disconnect = vi.fn();
  });
  const context = { sampleRate: rate, audioWorklet: { addModule: vi.fn() },
    createMediaStreamSource: () => ({ connect: vi.fn(), disconnect: vi.fn() }) };
  const stream = { getTracks: () => [{ stop: vi.fn() }] };
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: async () => stream } });
  const clip = vi.fn(), heard = vi.fn(), level = vi.fn(), pcm = vi.fn();
  const capture = new VoiceCapture(context as unknown as AudioContext, limit, clip, heard, level, pcm);
  await capture.open(new AbortController().signal);
  function feed(seconds: number, value: number) {
    const samples = new Float32Array(Math.round(rate * seconds)).fill(value);
    for (let start = 0; start < samples.length; start += 1024)
      port.onmessage({ data: samples.subarray(start, start + 1024) });
  }
  return { feed, capture, clip, heard, level, pcm };
}

it("linearly interpolates non-integer sample positions and preserves 16 kHz input", () => {
  const input = Float32Array.from({ length: 441 }, (_, i) => i);
  const output = resampleTo16k(input, 44100);
  expect(output).toHaveLength(160);
  expect(output[1]).toBeCloseTo(2.75625, 5);
  expect(output[159]).toBeCloseTo(159 * 441 / 160, 4);
  expect(resampleTo16k(input, 16000)).toBe(input);
});

it.each([44100, 48000])("preserves manual pauses and caps upload length at %i Hz", async (rate) => {
  const { feed, capture, clip } = await microphone(rate, 32000);
  capture.reset("manual");
  feed(0.1, 0.2); feed(1.3, 0); feed(0.1, 0.3);
  expect(clip).not.toHaveBeenCalled();
  capture.finish();
  expect(clip.mock.calls[0][0]).toHaveLength(24000);
  capture.reset("manual"); feed(2.2, 0.25); capture.finish();
  expect(clip).toHaveBeenCalledTimes(2);
  expect(clip.mock.calls[1][0]).toHaveLength(32000);
  capture.close();
});

it.each([16000, 44100, 48000])("drops short voiced noise and waits for 1.1 s of silence at %i Hz", async (rate) => {
  const { feed, capture, clip, heard } = await microphone(rate);
  capture.reset("vad");
  feed(0.2, 0); feed(0.349, 0.3); feed(1.1, 0);
  expect(heard).not.toHaveBeenCalled();
  expect(clip).not.toHaveBeenCalled();
  feed(0.35, 0.3); feed(0.7, 0); feed(0.1, 0.3); feed(1.09, 0);
  expect(heard).toHaveBeenCalledOnce();
  expect(clip).not.toHaveBeenCalled();
  feed(0.01, 0);
  expect(clip).toHaveBeenCalledOnce();
  capture.close();
});

it.each([16000, 48000])("reports normalized input levels in 100 ms windows at %i Hz, including silence", async (rate) => {
  const { capture, feed, level, heard } = await microphone(rate);
  capture.reset("vad");
  feed(0.09, 0.005);
  expect(level).not.toHaveBeenCalled();
  feed(0.01, 0.005);
  const quietLevel = level.mock.calls[0][0];
  expect(quietLevel).toBeGreaterThan(0);
  expect(quietLevel).toBeLessThan(1);
  feed(0.25, 0.005);
  expect(heard).toHaveBeenCalledOnce();
  feed(0.2, 1);
  expect(level).toHaveBeenLastCalledWith(1);
  feed(0.25, 0);
  expect(level).toHaveBeenLastCalledWith(0);
  capture.reset("paused");
  level.mockClear();
  feed(0.2, 1);
  expect(level).not.toHaveBeenCalled();
  capture.close();
});

it.each([16000, 44100, 48000])("streams contiguous 100 ms PCM windows at %i Hz and retains the command onset", async (rate) => {
  const { capture, feed, pcm, clip } = await microphone(rate);
  capture.reset("stream");
  feed(0.25, 0.5);
  expect(pcm).toHaveBeenCalledTimes(2);
  const buffer = pcm.mock.calls[0][0];
  expect(buffer.byteLength).toBe(3200);
  expect(new DataView(buffer).getInt16(0, true)).toBe(16383);
  capture.reset("command");
  feed(0.35, 0.25); feed(0.99, 0);
  expect(clip).not.toHaveBeenCalled();
  feed(0.01, 0);
  expect(clip.mock.calls[0][0][0]).toBe(0.5);
  expect(pcm).toHaveBeenCalledTimes(2);
  capture.close();
});

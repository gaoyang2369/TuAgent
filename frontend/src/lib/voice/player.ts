import { ApiError } from "../../api/client";
import { voiceApi, type VoiceConfig } from "../../api/voice";
import { speechText } from "./speechText";

export function chime(context: AudioContext) {
  [880, 1100].forEach((frequency, i) => {
    const tone = context.createOscillator(), gain = context.createGain();
    const start = context.currentTime + i * 0.075;
    tone.frequency.value = frequency;
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(0.045, start + 0.008);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.07);
    tone.connect(gain).connect(context.destination);
    tone.onended = () => { tone.disconnect(); gain.disconnect(); };
    tone.start(start); tone.stop(start + 0.075);
  });
}

function until(target: EventTarget, event: string, signal: AbortSignal) {
  signal.throwIfAborted();
  return new Promise<void>((resolve, reject) => {
    const listeners = new AbortController();
    const cleanup = () => { listeners.abort(); signal.removeEventListener("abort", abort); };
    const abort = () => { cleanup(); reject(new DOMException("Aborted", "AbortError")); };
    signal.addEventListener("abort", abort, { once: true });
    target.addEventListener(event, () => { cleanup(); resolve(); }, { signal: listeners.signal });
    target.addEventListener("error", () => {
      cleanup(); reject(new Error("播放失败，请检查声音设置"));
    }, { signal: listeners.signal });
  });
}

async function playStream(body: ReadableStream<Uint8Array>, signal: AbortSignal) {
  signal.throwIfAborted();
  const media = new MediaSource(), audio = new Audio();
  const url = URL.createObjectURL(media);
  const reader = body.getReader(), lifetime = new AbortController();
  const stop = () => { lifetime.abort(); void reader.cancel().catch(() => {}); };
  signal.addEventListener("abort", stop, { once: true });
  try {
    audio.src = url;
    await until(media, "sourceopen", lifetime.signal);
    const buffer = media.addSourceBuffer("audio/mpeg");
    async function feed() {
      while (true) {
        const { done, value } = await reader.read();
        lifetime.signal.throwIfAborted();
        if (done) break;
        buffer.appendBuffer(new Uint8Array(value));
        await until(buffer, "updateend", lifetime.signal);
      }
      media.endOfStream();
    }
    await Promise.all([feed(), until(audio, "ended", lifetime.signal), audio.play()]);
  } finally {
    stop(); signal.removeEventListener("abort", stop);
    reader.releaseLock();
    audio.pause(); audio.removeAttribute("src"); audio.load();
    URL.revokeObjectURL(url);
  }
}

export async function playAnswer(context: AudioContext, answer: string, mode: VoiceConfig["tts_mode"], signal: AbortSignal, onFallback?: (message: string) => void) {
  const spoken = speechText(answer);
  if (!spoken) return;
  if (mode === "server") {
    try {
      const response = await voiceApi.speech(spoken, signal);
      if (response.body && window.MediaSource?.isTypeSupported("audio/mpeg")) {
        await playStream(response.body, signal);
      } else {
        const buffer = await context.decodeAudioData(await response.arrayBuffer());
        signal.throwIfAborted();
        const node = context.createBufferSource();
        node.buffer = buffer; node.connect(context.destination);
        try {
          node.start();
          await until(node, "ended", signal);
        } finally { node.stop(); node.disconnect(); }
      }
      return;
    } catch (error) {
      signal.throwIfAborted();
      if (error instanceof ApiError) onFallback?.(error.message);
    }
  }
  if (!window.speechSynthesis) throw new Error("浏览器没有可用的语音播报引擎");
  signal.throwIfAborted();
  const utterance = new SpeechSynthesisUtterance(spoken);
  utterance.lang = "zh-CN";
  try {
    window.speechSynthesis.speak(utterance);
    await until(utterance, "end", signal);
  } finally { window.speechSynthesis.cancel(); }
}

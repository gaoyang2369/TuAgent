import { api, json, request } from "./client";

export interface VoiceConfig {
  enabled: boolean;
  asr_available: boolean;
  kws_mode?: "server_ws" | "server_asr";
  asr_provider?: "local_sherpa" | "openai";
  tts_mode: "server" | "browser";
  wake_words: string[];
  max_audio_bytes: number;
}

export const voiceApi = {
  config: (signal: AbortSignal) => api<VoiceConfig>("/voice/config", { signal }),
  wakeTicket: (signal: AbortSignal) => api<{ ticket: string }>("/voice/wake/ticket", { method: "POST", signal }),
  transcribe(audio: Blob, signal: AbortSignal) {
    const form = new FormData();
    form.append("audio", audio, "voice.wav");
    return api<{ text: string }>("/voice/asr", { method: "POST", body: form, signal });
  },
  speech(text: string, signal: AbortSignal) {
    return request("/voice/tts", { ...json("POST", { text }), signal });
  },
};

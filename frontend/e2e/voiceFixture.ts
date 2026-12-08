import { expect, type Page } from "@playwright/test";

export async function mockVoice(page: Page, transcript: string) {
  let uploads = 0;
  await page.route("**/api/v1/voice/config", (route) => route.fulfill({ json: {
    enabled: true, asr_available: true, tts_mode: "browser",
    max_audio_bytes: 1024 * 1024, wake_words: ["你好小图"],
  } }));
  await page.route("**/api/v1/voice/asr", (route) => {
    expect(route.request().postDataBuffer()?.includes(Buffer.from("RIFF"))).toBe(true);
    uploads++;
    return route.fulfill({ json: { text: transcript, raw_text: transcript, duration_ms: 20 } });
  });
  await page.addInitScript(() => {
    // Drive the real capture worklet with a synthetic audio track.
    const tracks: MediaStreamTrack[] = [];
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", { value: async () => {
      const context = new AudioContext({ sampleRate: 16000 });
      await context.resume();
      const destination = context.createMediaStreamDestination();
      const tone = context.createOscillator(), volume = context.createGain();
      volume.gain.value = 0; tone.connect(volume).connect(destination); tone.start();
      window.addEventListener("voice-test-tone", () => {
        volume.gain.setValueAtTime(0.2, context.currentTime);
        volume.gain.setValueAtTime(0, context.currentTime + 0.35);
      }, { once: true });
      tracks.push(...destination.stream.getTracks());
      return destination.stream;
    } });
    Object.defineProperty(window, "speechSynthesis", { value: {
      speak: (utterance: SpeechSynthesisUtterance) => { document.body.dataset.spoken = utterance.text; },
      cancel: () => { document.body.dataset.stopped = "yes"; },
    } });
    Object.defineProperty(window, "SpeechSynthesisUtterance", { value: class extends EventTarget { constructor(public text: string) { super(); } } });
    window.addEventListener("voice-test-tracks", () => {
      document.body.dataset.liveTracks = String(tracks.filter((t) => t.readyState === "live").length);
    });
  });
  return () => uploads;
}

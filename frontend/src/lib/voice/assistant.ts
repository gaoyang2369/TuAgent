import { ApiError } from "../../api/client";
import { voiceApi, type VoiceConfig } from "../../api/voice";
import { chime } from "./chime";
import { VoiceCapture, sampleRate, wav, type CaptureMode } from "./recorder";
import { WakeSocketClient } from "./wakeSocket";
import { normalizeSpokenIntent, openWakeDetector, wakeQuestion } from "./wakeWord";

export type VoiceState = "OFF" | "STANDBY" | "LISTENING" | "RECOGNIZING";
export interface VoiceView {
  state: VoiceState;
  opening: boolean;
  level: number;
  caption: string;
  error: string;
  wakeMode: "local_wasm" | "server_ws" | "server_asr";
  socketReady: boolean;
  wakePulse: number;
  awaitingSpeech: boolean;
}
export interface VoiceActions {
  question: (text: string, source?: string) => void;
}
const idle: VoiceView = { state: "OFF", opening: false, level: 0, caption: "", error: "",
  wakeMode: "server_asr", socketReady: false, wakePulse: 0, awaitingSpeech: false };
const emptySpeech = "未识别到有效语音，请检查麦克风输入或靠近麦克风重试";

export class VoiceAssistant {
  view = idle;
  private scope?: AbortController;
  private clipRequest?: AbortController;
  private context?: AudioContext;
  private capture?: VoiceCapture;
  private config?: VoiceConfig;
  private socket?: WakeSocketClient;
  private detector?: Awaited<ReturnType<typeof openWakeDetector>>;
  private standbyCapture: CaptureMode = "paused";
  private nextStandbyAsr = 0;
  private manual = false;
  private timer?: ReturnType<typeof setTimeout>;
  private captionTimer?: ReturnType<typeof setTimeout>;
  constructor(private changed: (view: VoiceView) => void, private actions: () => VoiceActions) {}

  private update(patch: Partial<VoiceView>) {
    if (patch.caption !== undefined) clearTimeout(this.captionTimer);
    this.view = { ...this.view, ...patch };
    this.changed(this.view);
  }

  private transition(state: VoiceState, capture: CaptureMode, patch: Partial<VoiceView> = {}) {
    clearTimeout(this.timer);
    this.clipRequest?.abort();
    this.clipRequest = undefined;
    this.capture?.reset(capture);
    this.update({ state, awaitingSpeech: false, ...patch });
  }

  close() {
    this.scope?.abort();
    this.scope = undefined;
    this.socket?.close();
    this.socket = undefined;
    this.standbyCapture = "paused";
    this.nextStandbyAsr = 0;
    this.capture?.close();
    this.capture = undefined;
    if (this.context) void this.context.close().catch(() => {});
    this.context = undefined;
    this.detector = undefined;
    this.config = undefined;
    this.transition("OFF", "paused", idle);
  }

  private failed(error: unknown) {
    this.close();
    const message = error instanceof Error ? error.message : "语音功能暂不可用，请重试";
    this.update({ error: error instanceof DOMException && error.name === "NotAllowedError"
      ? "麦克风权限被拒绝，请在浏览器中允许使用麦克风后重试" : message });
  }

  resumeHandoff(text: string, source: string) {
    // The monitor has already recognized this question, even if mic setup here fails.
    this.actions().question(text, source);
    void this.open();
  }

  async open(mode: "standby" | "listen" = "standby") {
    if (this.scope) return;
    const scope = this.scope = new AbortController();
    this.update({ opening: true, error: "", caption: "" });
    try {
      if (window.isSecureContext === false || !navigator.mediaDevices?.getUserMedia)
        throw new Error("语音功能需要 HTTPS 或本地 localhost 环境及支持麦克风的浏览器");
      const context = this.context = new AudioContext();
      const [config] = await Promise.all([voiceApi.config(scope.signal), context.resume()]);
      scope.signal.throwIfAborted();
      if (!config.enabled || !config.asr_available) throw new Error("语音识别未启用，请联系管理员配置语音服务");
      this.config = config;
      const limit = Math.min(sampleRate * 60, Math.floor((config.max_audio_bytes - 44) / 2));
      if (limit < 1) throw new Error("语音上传大小上限不足");
      const capture = this.capture = new VoiceCapture(context, limit,
        (clip) => void this.handleClip(clip), () => this.speechStarted(),
        (level) => { if (level !== this.view.level) this.update({ level }); },
        (frame) => this.socket?.send(frame));
      await capture.open(scope.signal);
      scope.signal.throwIfAborted();
      // A shortcut can capture immediately while the optional WASM worker initializes.
      if (mode === "listen") this.listen(true);
      if (config.kws_mode === "server_ws") {
        this.startSocket();
      } else {
        const detector = await openWakeDetector(scope.signal).catch(() => undefined);
        scope.signal.throwIfAborted();
        this.detector = detector;
        this.standbyCapture = "vad";
        this.update({ wakeMode: this.detector ? "local_wasm" : "server_asr" });
      }
      if (this.view.state === "OFF" || this.view.state === "STANDBY") this.rest();
    } catch (error) {
      if (this.scope === scope) this.failed(error);
    }
  }

  private startSocket() {
    this.standbyCapture = "stream";
    this.update({ wakeMode: "server_ws" });
    this.socket = new WakeSocketClient(() => {
      if (this.view.state === "STANDBY") {
        chime(this.context!);
        this.listen(false);
        this.socket?.reset();
      }
    }, () => {
      this.socket = undefined;
      this.standbyCapture = "vad";
      this.update({ wakeMode: "server_asr" });
      if (this.view.state === "STANDBY") this.rest();
    }, (socketReady) => this.update({ socketReady }));
    void this.socket.connect();
  }

  private speechStarted() {
    if (!this.view.awaitingSpeech) return;
    clearTimeout(this.timer);
    this.update({ awaitingSpeech: false });
  }

  private rest(error = "") {
    this.socket?.reset();
    this.transition("STANDBY", this.standbyCapture, { opening: false, wakePulse: 0, caption: "", error });
  }

  private listen(manual: boolean) {
    this.manual = manual;
    this.transition("LISTENING", manual ? "manual" : "command", { opening: false, error: "",
      caption: "", wakePulse: manual ? 0 : 1, awaitingSpeech: !manual });
    if (!manual) this.timer = setTimeout(() => this.rest(), 8000);
  }

  shortcut() {
    if (this.view.opening) return;
    switch (this.view.state) {
      case "OFF": void this.open("listen"); break;
      case "STANDBY": this.listen(true); break;
      case "LISTENING": this.finishRecording(); break;
    }
  }

  cancelRecording() {
    if (this.view.state === "LISTENING" || this.view.state === "RECOGNIZING") this.rest();
  }

  finishRecording() {
    if (this.view.state === "LISTENING" && !this.capture?.finish()) this.rest();
  }

  private async handleClip(clip: Float32Array) {
    const config = this.config;
    const standby = this.view.state === "STANDBY";
    if (!config || this.clipRequest || (!standby && this.view.state !== "LISTENING")) return;
    if (!standby) this.transition("RECOGNIZING", "paused");
    const request = this.clipRequest = new AbortController();
    try {
      if (standby && this.detector) {
        const hit = await this.detector.detect(clip);
        if (request.signal.aborted) return;
        if (hit === undefined) {
          this.detector = undefined;
          this.update({ wakeMode: "server_asr" });
        } else if (!config.wake_words.includes(hit)) return;
      }
      if (standby && !this.detector) {
        if (Date.now() < this.nextStandbyAsr) return;
        this.nextStandbyAsr = Date.now() + 1500;
      }
      const text = clip.length ? (await voiceApi.transcribe(wav(clip), request.signal)).text.trim() : "";
      if (request.signal.aborted) return;
      if (!normalizeSpokenIntent(text)) {
        if (!standby) this.rest(this.manual ? emptySpeech : "");
        return;
      }
      const tail = wakeQuestion(text, config.wake_words);
      if (standby && tail === null && !this.detector) {
        const chars = Array.from(text);
        const heard = chars.length > 32 ? chars.slice(0, 32).join("") + "…" : text;
        this.update({ caption: `已听到「${heard}」，未命中唤醒词` });
        this.captionTimer = setTimeout(() => this.update({ caption: "" }), 3000);
        return;
      }
      const prompt = tail ?? text;
      const intent = normalizeSpokenIntent(prompt);
      if (standby) chime(this.context!);
      if (!intent) {
        this.listen(false);
        return;
      }
      this.rest();
      if (!/^(取消|算了|没事了|不用了|关闭)$/.test(intent)) this.actions().question(prompt);
    } catch (error) {
      if (request.signal.aborted) return;
      if (error instanceof ApiError && (error.status === 401 || error.status === 403 ||
        ["VOICE_ASR_AUTH_FAILED", "VOICE_ASR_QUOTA_EXHAUSTED", "VOICE_ASR_UNAVAILABLE"].includes(error.code)))
        this.failed(error);
      else if (!standby) this.rest(error instanceof Error ? error.message : "语音识别暂时中断，请稍后再试");
    } finally {
      if (this.clipRequest === request) {
        this.clipRequest = undefined;
        if (standby) this.capture?.reset(this.standbyCapture);
      }
    }
  }
}

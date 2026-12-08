import { ApiError } from "../../api/client";
import { voiceApi, type VoiceConfig } from "../../api/voice";
import { VoiceCapture, sampleRate, wav } from "./recorder";
import { chime, playAnswer } from "./player";
import { openWakeDetector, wakeQuestion } from "./wakeWord";

export type VoiceState = "OFF" | "STANDBY" | "LISTENING" | "RECOGNIZING" | "THINKING" | "RECOGNIZING_STOP" | "SPEAKING" | "FOLLOW_UP";
export interface VoiceView {
  state: VoiceState;
  standby: boolean;
  opening: boolean;
  level: number;
  caption: string;
  error: string;
  local: boolean;
}
export interface VoiceActions {
  question: (text: string, standby: boolean, source?: string) => Promise<void | string>;
  interrupt?: () => boolean;
}
const idle: VoiceView = { state: "OFF", standby: false, opening: false, level: 0, caption: "", error: "", local: false };
const emptySpeech = "未识别到有效语音，请检查麦克风输入或靠近麦克风重试";
const stopCommand = /^(?:停止|停止生成|停止播报|暂停播报)[。！!，,\s]*$/;

export class VoiceAssistant {
  view = idle;
  private scope?: AbortController;
  private output?: AbortController;
  private clipRequest?: AbortController;
  private context?: AudioContext;
  private capture?: VoiceCapture;
  private config?: VoiceConfig;
  private detector?: Awaited<ReturnType<typeof openWakeDetector>>;
  private timer?: ReturnType<typeof setTimeout>;
  private captionTimer?: ReturnType<typeof setTimeout>;
  private revision = 0;
  constructor(private changed: (view: VoiceView) => void, private actions: () => VoiceActions) {}

  private update(patch: Partial<VoiceView>) {
    if (patch.caption !== undefined) {
      clearTimeout(this.captionTimer);
      this.captionTimer = undefined;
    }
    this.view = { ...this.view, ...patch };
    this.changed(this.view);
  }

  private transition(state: VoiceState, capture: "paused" | "manual" | "vad") {
    clearTimeout(this.timer);
    this.clipRequest?.abort();
    this.clipRequest = undefined;
    this.revision++;
    this.capture?.reset(capture);
    this.update({ state });
  }

  close() {
    this.scope?.abort();
    this.scope = undefined;
    this.output?.abort();
    this.output = undefined;
    this.capture?.close();
    this.capture = undefined;
    if (this.context) void this.context.close().catch(() => {});
    this.context = undefined;
    this.detector = undefined;
    this.config = undefined;
    clearTimeout(this.timer);
    this.clipRequest?.abort();
    this.revision++;
    this.update(idle);
  }

  private failed(error: unknown) {
    this.close();
    const message = error instanceof Error ? error.message : "语音功能暂不可用，请重试";
    this.update({ error: error instanceof DOMException && error.name === "NotAllowedError"
      ? "麦克风权限被拒绝，请在浏览器中允许使用麦克风后重试" : message });
  }

  async open(standby: boolean, draft?: { text: string; source: string }) {
    if (this.scope) return;
    const scope = this.scope = new AbortController();
    this.update({ standby, opening: true, error: "", caption: draft?.text ?? "" });
    // A recognized monitor question can start even if audio setup on the new page fails.
    const transferred = draft && this.actions().question(draft.text, standby, draft.source).catch((error) => {
      if (this.scope === scope) this.failed(error);
    });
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
        (level) => { if (level !== this.view.level) this.update({ level }); });
      await capture.open(scope.signal);
      scope.signal.throwIfAborted();
      const discovery = openWakeDetector(scope.signal).catch(() => undefined).then((detector) => {
        if (this.scope !== scope) return;
        this.detector = detector;
        this.update({ local: !!detector });
      });
      // Decide locally before any standby uploads. Push-to-talk can start immediately.
      if (standby) await discovery;
      scope.signal.throwIfAborted();
      this.update({ opening: false });
      if (transferred) await this.run(() => transferred);
      else if (standby) this.rest();
      else this.listen(true);
    } catch (error) {
      if (this.scope === scope) this.failed(error);
    }
  }

  private speechStarted() {
    if (this.view.state === "FOLLOW_UP") {
      // Keep pre-roll and the first syllable in the same recording.
      clearTimeout(this.timer);
      this.update({ state: "LISTENING" });
    } else if (this.view.state === "LISTENING") clearTimeout(this.timer);
  }

  private rest() {
    if (this.view.standby) this.transition("STANDBY", "vad");
    else this.close();
  }

  private listen(manual: boolean) {
    this.output?.abort();
    this.output = undefined;
    this.update({ error: "", caption: this.captionTimer !== undefined ? "" : this.view.caption });
    this.transition("LISTENING", manual ? "manual" : "vad");
    if (!manual) this.timer = setTimeout(() => this.rest(), 8000);
  }

  record() {
    if (this.view.opening) return;
    switch (this.view.state) {
      case "OFF": void this.open(false); break;
      case "LISTENING": this.capture?.finish(); break;
      case "THINKING":
      case "RECOGNIZING_STOP": this.actions().interrupt?.(); break;
      case "RECOGNIZING": break;
      default: this.listen(true);
    }
  }

  cancelRecording() {
    if (this.view.state === "LISTENING") this.rest();
  }

  finishRecording() {
    if (this.view.state === "LISTENING") this.capture?.finish();
  }

  private async handleClip(clip: Float32Array) {
    const state = this.view.state, revision = this.revision, config = this.config;
    if (!config || this.clipRequest || state === "OFF") return;
    const request = this.clipRequest = new AbortController();
    try {
      if (!clip.length) {
        this.rest();
        this.update({ error: emptySpeech });
        return;
      }
      if (state === "STANDBY" || state === "SPEAKING") {
        const hit = await this.detector?.detect(clip);
        if (revision !== this.revision) return;
        if (hit === undefined && this.detector) {
          this.detector = undefined;
          this.update({ local: false });
        }
        if (state === "SPEAKING") {
          // Only a local stop command may interrupt playback. Never upload its echo.
          if (hit && stopCommand.test(hit)) this.stopSpeaking();
          return;
        }
        if (hit !== undefined && !config.wake_words.includes(hit)) return;
      }
      // Keep the revision and request alive while capture is paused for ASR.
      this.update({ state: state === "THINKING" ? "RECOGNIZING_STOP" : "RECOGNIZING", error: "" });
      const { text } = await voiceApi.transcribe(wav(clip), request.signal);
      if (revision !== this.revision) return;
      const question = text.trim();
      if (!question && state !== "THINKING") {
        this.rest();
        this.update({ error: emptySpeech });
        return;
      }
      if (stopCommand.test(question) && this.actions().interrupt?.()) {
        if (state !== "THINKING") this.rest();
        return;
      }
      if (state === "THINKING") return;
      if (state === "STANDBY") {
        const tail = wakeQuestion(question, config.wake_words);
        if (tail === null && !this.detector) {
          const chars = Array.from(question);
          const heard = chars.length > 32 ? chars.slice(0, 32).join("") + "…" : question;
          this.update({ caption: `已听到「${heard}」，未命中唤醒词` });
          this.captionTimer = setTimeout(() => this.update({ caption: "" }), 3000);
          return;
        }
        const prompt = tail ?? question;
        chime(this.context!);
        if (prompt) await this.ask(prompt);
        else {
          this.update({ caption: "请说问题" });
          this.listen(false);
        }
      } else await this.ask(question);
    } catch (error) {
      if (revision !== this.revision) return;
      const fatal = (error instanceof ApiError && (error.status === 401 || error.status === 403 ||
        ["VOICE_ASR_AUTH_FAILED", "VOICE_ASR_QUOTA_EXHAUSTED", "VOICE_ASR_UNAVAILABLE"].includes(error.code))) ||
        (error instanceof DOMException && error.name === "NotAllowedError");
      if (!this.view.standby || fatal) this.failed(error);
      else {
        if (state === "LISTENING") this.rest();
        this.update({ error: error instanceof ApiError ? error.message : "语音识别暂时中断，请稍后再试" });
      }
    } finally {
      if (this.clipRequest === request) this.clipRequest = undefined;
      if (revision === this.revision) {
        this.capture?.reset(state === "SPEAKING" && !this.detector ? "paused" : "vad");
        if (this.view.state !== state) this.update({ state });
      }
    }
  }

  private ask(text: string) {
    this.update({ caption: text });
    return this.run(() => this.actions().question(text, this.view.standby));
  }

  async run(operation: () => Promise<string | void>) {
    if (!this.scope || this.view.opening) { await operation(); return; }
    this.output?.abort();
    this.transition("THINKING", "vad");
    const revision = this.revision;
    try {
      const answer = await operation();
      if (revision !== this.revision) return;
      if (!answer) { this.rest(); return; }
      this.transition("SPEAKING", this.detector ? "vad" : "paused");
      const output = this.output = new AbortController();
      try {
        await playAnswer(this.context!, answer, this.config!.tts_mode, output.signal,
          (message) => this.update({ error: message }));
        if (!output.signal.aborted) this.followUp();
      } catch (error) {
        if (!output.signal.aborted) this.failed(error);
      }
    } catch (error) {
      if (revision === this.revision) this.failed(error);
    }
  }

  stopSpeaking() {
    if (this.view.state !== "SPEAKING") return;
    this.output?.abort();
    this.followUp();
  }

  private followUp() {
    this.transition("FOLLOW_UP", "paused");
    this.timer = setTimeout(() => {
      this.capture?.reset("vad");
      this.timer = setTimeout(() => this.rest(), 8000);
    }, 350);
  }
}

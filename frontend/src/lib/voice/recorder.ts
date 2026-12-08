import workletUrl from "./pcm-worklet.js?url&no-inline";

export const sampleRate = 16000;
export const micConstraints = { audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } };

export function wav(samples: Float32Array) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);
  function label(offset: number, word: string) {
    for (const c of word) view.setUint8(offset++, c.charCodeAt(0));
  }
  label(0, "RIFF"); view.setUint32(4, buffer.byteLength - 8, true);
  label(8, "WAVEfmt "); view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true); view.setUint16(34, 16, true);
  label(36, "data"); view.setUint32(40, buffer.byteLength - 44, true);
  samples.forEach((value, i) => view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, value)) * 32767, true));
  return new Blob([buffer], { type: "audio/wav" });
}

export class VoiceCapture {
  private stream?: MediaStream;
  private node?: AudioWorkletNode;
  private source?: MediaStreamAudioSourceNode;
  private mode: "paused" | "vad" | "manual" = "paused";
  private frames: Float32Array[] = [];
  private preroll: Float32Array[] = [];
  private length = 0;
  private quiet = 0;
  private heard = false;
  private floor = 0.003;
  constructor(private context: AudioContext, private limit: number,
    private onClip: (samples: Float32Array) => void, private onSpeech: () => void) {}

  async open(signal: AbortSignal) {
    const stream = await navigator.mediaDevices.getUserMedia(micConstraints);
    if (signal.aborted) { stream.getTracks().forEach((t) => t.stop()); signal.throwIfAborted(); }
    this.stream = stream;
    await this.context.audioWorklet.addModule(workletUrl);
    signal.throwIfAborted();
    this.source = this.context.createMediaStreamSource(stream);
    this.node = new AudioWorkletNode(this.context, "tuagent-voice-frames");
    this.node.port.onmessage = (event: MessageEvent<Float32Array>) => this.frame(event.data);
    this.source.connect(this.node);
    // The worklet emits silent output. Connecting keeps its render graph active.
    this.node.connect(this.context.destination);
  }

  reset(mode: typeof this.mode) {
    this.mode = mode;
    this.frames = []; this.preroll = []; this.length = this.quiet = 0; this.heard = false;
  }

  private frame(frame: Float32Array) {
    if (this.mode === "paused") return;
    let energy = 0;
    for (const sample of frame) energy += sample * sample;
    const rms = Math.sqrt(energy / frame.length);
    const voiced = rms > Math.max(0.009, this.floor * 3);
    if (!voiced && !this.heard) this.floor = this.floor * 0.95 + rms * 0.05;
    if (!voiced && !this.heard && this.mode === "vad") {
      this.preroll.push(frame);
      if (this.preroll.length > 3) this.preroll.shift();
      return;
    }
    if (voiced && !this.heard) {
      this.onSpeech(); this.heard = true;
      this.frames.push(...this.preroll);
      this.length += this.preroll.reduce((sum, f) => sum + f.length, 0);
      this.preroll = [];
    }
    this.frames.push(frame); this.length += frame.length;
    this.quiet = voiced ? 0 : this.quiet + frame.length;
    if ((this.heard && this.quiet >= sampleRate * 0.65) || this.length >= this.limit) this.finish();
  }

  finish() {
    const clip = new Float32Array(Math.min(this.length, this.limit));
    let offset = 0;
    for (const frame of this.frames) {
      const count = Math.min(frame.length, clip.length - offset);
      clip.set(frame.subarray(0, count), offset); offset += count;
    }
    this.reset("paused");
    this.onClip(clip);
  }

  close() {
    this.reset("paused");
    this.stream?.getTracks().forEach((t) => t.stop());
    if (this.node) { this.node.port.onmessage = null; this.node.port.close(); this.node.disconnect(); }
    this.source?.disconnect();
  }
}

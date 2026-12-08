import type { CSSProperties } from "react";
import "./voice-overlay.css";
import { createPortal } from "react-dom";
import { Check, X, VolumeX } from "lucide-react";
import type { VoiceAssistant, VoiceView } from "../lib/voice/assistant";

const messages = {
  LISTENING: "我在听，请说指令",
  RECOGNIZING: "正在识别语音",
  THINKING: "正在分析问题",
  RECOGNIZING_STOP: "正在识别中止指令",
  SPEAKING: "正在朗读回答",
  FOLLOW_UP: "可直接继续追问",
};

export default function VoiceOverlay({ assistant, view }: { assistant: VoiceAssistant; view: VoiceView }) {
  const { state, level, caption, wakePulse } = view;
  if (state === "OFF" || state === "STANDBY") return null;
  return createPortal(<div className="voice-overlay" data-state={state} data-awaiting-speech={view.awaitingSpeech}
    style={{ "--voice-level": level } as CSSProperties}>
    <div className="voice-edges" aria-hidden="true" />
    {wakePulse > 0 && <div key={wakePulse} className="voice-pulse" data-wake-pulse={wakePulse} aria-hidden="true" />}
    <section className="voice-island" aria-label="语音助手">
      <div className="voice-orb" aria-hidden="true" />
      <div className="voice-island-copy">
        <strong>{messages[state]}</strong>
        {caption && caption !== "请说问题" && <small>{caption}</small>}
      </div>
      <div className="voice-wave" aria-hidden="true">
        {[0.4, 0.72, 1, 0.63, 0.32].map((height, i) =>
          <i key={i} style={{ "--bar": height, animationDelay: `${i * -110}ms` } as CSSProperties} />)}
      </div>
      {state === "LISTENING" && <>
        <button type="button" onClick={() => assistant.finishRecording()} aria-label="结束收音并发送" title="结束收音并发送"><Check size={17} /></button>
        <button type="button" onClick={() => assistant.cancelRecording()} aria-label="取消录音" title="取消录音"><X size={16} /></button>
      </>}
      {state === "SPEAKING" && <button type="button" onClick={() => assistant.stopSpeaking()} aria-label="停止播报" title="停止播报"><VolumeX size={17} /></button>}
      {state === "FOLLOW_UP" && <button type="button" onClick={() => assistant.cancelRecording()} aria-label="结束追问" title="结束追问"><X size={16} /></button>}
    </section>
  </div>, document.body);
}

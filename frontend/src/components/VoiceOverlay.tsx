import { Tooltip } from "./primitives";
import type { CSSProperties } from "react";
import "./voice-overlay.css";
import { createPortal } from "react-dom";
import { Check, X } from "lucide-react";
import type { VoiceAssistant, VoiceView } from "../lib/voice/assistant";

const messages = {
  LISTENING: "我在听，请说指令",
  RECOGNIZING: "正在识别语音",
};

export default function VoiceOverlay({ assistant, view }: { assistant: VoiceAssistant; view: VoiceView }) {
  const { state, level, caption, wakePulse } = view;
  const active = state === "LISTENING" || state === "RECOGNIZING";
  return createPortal(<div className="voice-overlay" data-state={state} hidden={!active} inert={!active} data-awaiting-speech={view.awaitingSpeech}
    style={{ "--voice-level": level } as CSSProperties}>
    <div className="voice-edges" aria-hidden="true" />
    {wakePulse > 0 && <div key={wakePulse} className="voice-pulse" data-wake-pulse={wakePulse} aria-hidden="true" />}
    {active && <section className="voice-island" aria-label="语音助手">
      <div className="voice-orb" aria-hidden="true" />
      <div className="voice-island-copy">
        <strong>{messages[state]}</strong>
        {caption && caption !== "请说问题" && <small>{caption}</small>}
      </div>
      <div className="voice-wave" aria-hidden="true">
        {[0.4, 0.72, 1, 0.63, 0.32].map((height, i) =>
          <i key={i} style={{ "--bar": height, animationDelay: `${i * -110}ms` } as CSSProperties} />)}
      </div>
      {state === "LISTENING" &&
        <Tooltip content="结束收音并发送" side="top"><button type="button" onClick={() => assistant.finishRecording()} aria-label="结束收音并发送"><Check size={17} /></button></Tooltip>}
      <Tooltip content="取消语音输入" side="top"><button type="button" onClick={() => assistant.cancelRecording()} aria-label="取消语音输入"><X size={16} /></button></Tooltip>
    </section>}
  </div>, document.body);
}

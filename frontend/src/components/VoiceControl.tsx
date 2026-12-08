import { useEffect, useRef } from "react";
import { Mic, Radio, Square } from "lucide-react";
import type { VoiceAssistant, VoiceState, VoiceView } from "../lib/voice/assistant";

const labels: Record<VoiceState, string> = {
  OFF: "", STANDBY: "待命中", LISTENING: "聆听中", RECOGNIZING: "识别中…", THINKING: "分析中",
  RECOGNIZING_STOP: "分析中 · 识别中…", SPEAKING: "播报中", FOLLOW_UP: "可继续追问",
};

export default function VoiceControl({ assistant, view }: { assistant: VoiceAssistant; view: VoiceView }) {
  const pressed = useRef<number | null>(null);
  const thinking = view.state === "THINKING" || view.state === "RECOGNIZING_STOP";
  const showLevel = view.state === "LISTENING" || view.state === "STANDBY" || view.state === "FOLLOW_UP";
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!event.altKey || event.code !== "KeyV" || event.repeat || document.querySelector("dialog[open]")) return;
      event.preventDefault(); assistant.record();
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [assistant]);
  return <div className="voice-control" aria-label="语音交互">
    <button type="button" aria-pressed={view.standby} title="唤醒词：你好小图、小图小图。未安装本地模型时将语音短句发送到识别服务。"
      onClick={() => { if (view.standby || view.opening) assistant.close(); else { assistant.close(); void assistant.open(true); } }}>
      <Radio size={14} />语音待命
    </button>
    <button type="button" title="按住说话，松开发送；也可点击录音（Alt+V）" aria-keyshortcuts="Alt+V"
      disabled={view.state === "RECOGNIZING"}
      onPointerDown={(e) => {
        if (e.button !== 0 || view.opening) return;
        pressed.current = performance.now();
        e.currentTarget.setPointerCapture(e.pointerId);
        assistant.record();
      }}
      onPointerUp={() => {
        if (pressed.current !== null && performance.now() - pressed.current > 300) {
          if (!assistant.view.opening) assistant.finishRecording();
        }
        pressed.current = null;
      }}
      onPointerCancel={() => { pressed.current = null; assistant.close(); }}
      onClick={(e) => { if (e.detail === 0) assistant.record(); }}>
      <Mic size={14} />{view.state === "LISTENING" ? "结束录音" : thinking ? "中止分析" : "按住说话"}
    </button>
    {(view.opening || view.state !== "OFF") && <span className="voice-status" role="status">
      {view.opening ? "正在准备麦克风…" : labels[view.state]}
      {view.state === "STANDBY" && (view.local ? " · 本地唤醒" : " · 联网识别")}
    </span>}
    {showLevel && <span className="voice-level">
      <meter aria-label="麦克风输入电平" min={0} max={1} value={view.level} />
      {view.level ? "收音" : "静音"}
    </span>}
    {view.state === "SPEAKING" && <button type="button" onClick={() => assistant.stopSpeaking()}><Square size={12} />停止播报</button>}
    {view.state === "LISTENING" && <button type="button" onClick={() => assistant.cancelRecording()}>取消录音</button>}
    {view.state === "FOLLOW_UP" && !view.standby && <button type="button" onClick={() => assistant.close()}>结束追问</button>}
    {view.caption && <small className="voice-caption" aria-live="polite">{view.caption}</small>}
    {view.error && <small role="alert" className="voice-error">{view.error}</small>}
  </div>;
}

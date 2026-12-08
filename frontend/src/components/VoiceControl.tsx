import { Tooltip } from "./primitives";
import { useEffect } from "react";
import { Radio } from "lucide-react";
import type { VoiceAssistant, VoiceState, VoiceView } from "../lib/voice/assistant";

const labels: Record<VoiceState, string> = {
  OFF: "", STANDBY: "待命中", LISTENING: "聆听中", RECOGNIZING: "识别中…",
};

export default function VoiceControl({ assistant, view }: { assistant: VoiceAssistant; view: VoiceView }) {
  const enabled = view.opening || view.state !== "OFF";
  const showLevel = view.state === "LISTENING" || view.state === "STANDBY";
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!event.altKey || event.code !== "KeyV" || event.repeat || event.ctrlKey || event.metaKey || event.shiftKey || document.querySelector("dialog[open]")) return;
      event.preventDefault(); assistant.shortcut();
    }
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [assistant]);
  return <div className="voice-control" aria-label="语音交互">
    <Tooltip content="唤醒词：你好小图、小图小图。快捷键开始收音，再按一次提交。" side="top" shortcut="Alt+V"><button type="button" aria-pressed={enabled} aria-keyshortcuts="Alt+V"
      onClick={() => { if (enabled) assistant.close(); else void assistant.open(); }}>
      <Radio size={14} />语音待命
    </button></Tooltip>
    {enabled && <span className="voice-status" data-standby={view.state === "STANDBY"} role="status">
      {view.opening ? "正在准备麦克风…" : labels[view.state]}
      {view.state === "STANDBY" && (view.wakeMode === "local_wasm" ? " · 本地唤醒" : view.wakeMode === "server_ws" ? (view.socketReady ? " · 实时唤醒" : " · 正在连接") : " · 联网识别")}
    </span>}
    {showLevel && <span className="voice-level">
      <meter aria-label="麦克风输入电平" min={0} max={1} value={view.level} />
      {view.level ? "收音" : "静音"}
    </span>}
    {view.caption && <small className="voice-caption" aria-live="polite">{view.caption}</small>}
    {view.error && <small role="alert" className="voice-error">{view.error}</small>}
  </div>;
}

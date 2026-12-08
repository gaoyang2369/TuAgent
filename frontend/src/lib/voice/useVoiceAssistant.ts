import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { VoiceAssistant, type VoiceActions, type VoiceView } from "./assistant";

export function useVoiceAssistant(actions: VoiceActions) {
  const callbacks = useRef(actions);
  useLayoutEffect(() => { callbacks.current = actions; });
  const [view, setView] = useState<VoiceView>();
  const [assistant] = useState(() => new VoiceAssistant(setView, () => callbacks.current));
  useEffect(() => {
    const close = () => assistant.close();
    window.addEventListener("pagehide", close);
    return () => { window.removeEventListener("pagehide", close); close(); };
  }, [assistant]);
  return { assistant, view: view ?? assistant.view };
}

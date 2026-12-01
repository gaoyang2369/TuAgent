import { useEffect, useRef, useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import type { Source } from "../api/types";
import { displayDeviceText } from "../lib/devices";
import { copyText } from "../lib/clipboard";

export default function AnswerActions({ content, sources = [] }: { content: string; sources?: Source[] }) {
  const displayed = displayDeviceText(content, sources);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  async function copy() {
    try {
      await copyText(displayed);
      setError(""); setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1500);
    } catch { setCopied(false); setError("复制失败，请重试或导出 Markdown。"); }
  }
  function download() {
    let url: string | undefined;
    try {
      url = URL.createObjectURL(new Blob([displayed], { type: "text/markdown;charset=utf-8" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      const date = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
      const title = [...(displayed.match(/^#{1,6}\s+(.+)$/m)?.[1] || "回答")].filter((char) => char.charCodeAt(0) >= 32)
        .join("").replace(/[<>:"/\\|?*]/g, "").trim().slice(0, 60) || "回答";
      anchor.download = `TuAgent-${date}-${title}.md`;
      anchor.click();
      setError("");
    } catch { setError("导出失败，请重试。"); }
    finally { if (url) { const objectUrl = url; setTimeout(() => URL.revokeObjectURL(objectUrl), 1000); } }
  }
  return <div className="answer-actions">
    <button type="button" onClick={() => void copy()}>{copied ? <Check size={14} /> : <Copy size={14} />}<span aria-live="polite">{copied ? "已复制" : "复制回答"}</span></button>
    <button type="button" onClick={download}><Download size={14} />导出 Markdown</button>
    {error && <small role="alert">{error}</small>}
  </div>;
}

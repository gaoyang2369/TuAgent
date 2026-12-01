import { useEffect, useRef, useState } from "react";
import { Check, Copy, Download } from "lucide-react";

export default function AnswerActions({ content }: { content: string }) {
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  async function copy() {
    try {
      await navigator.clipboard.writeText(content);
      setError(""); setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 1500);
    } catch { setCopied(false); setError("复制失败，请重试或导出 Markdown。"); }
  }
  function download() {
    let url: string | undefined;
    try {
      url = URL.createObjectURL(new Blob([content], { type: "text/markdown;charset=utf-8" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "TuAgent-回答.md";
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

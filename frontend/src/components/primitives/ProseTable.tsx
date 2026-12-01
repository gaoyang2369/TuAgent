import { displayDeviceText } from "../../lib/devices";
import { copyText } from "../../lib/clipboard";
import { useEffect, useRef, useState } from "react";
import type { TableHTMLAttributes } from "react";
import type { Source } from "../../api/types";

export type ProseTableProps = TableHTMLAttributes<HTMLTableElement>;
export function ProseTable({ children, className = "", ...props }: ProseTableProps) {
  return <div className="ui-prose-table" role="region" aria-label={props["aria-label"] ?? "数据表格"} tabIndex={0}>
    <table {...props} className={className}>{children}</table>
  </div>;
}
export function isEvidenceReference(value: string): boolean {
  return /^[\w.-]+\/[\w.-]+\/(?:point|event|window|summary)\/\S+$/.test(value);
}
export interface EvidenceReferenceProps { value: string; sources?: Source[] }
export function EvidenceReference({ value, sources = [] }: EvidenceReferenceProps) {
  const [status, setStatus] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  if (!isEvidenceReference(value)) return <>{value}</>;
  const parts = value.split("/");
  return <span className="ui-reference-wrap"><button type="button" className="ui-reference"
    title={displayDeviceText(value, sources)} aria-label={`复制引用 ${displayDeviceText(value, sources)}`} onClick={async () => {
      clearTimeout(timer.current);
      try { await copyText(value); setStatus("已复制"); timer.current = setTimeout(() => setStatus(""), 1500); }
      catch { setStatus("复制失败，请从完整预览中复制"); }
    }}>{displayDeviceText(parts[0], sources)}/{parts[2]}/…/{parts.at(-1)}</button><span className="reference-feedback" role="status">{status}</span></span>;
}

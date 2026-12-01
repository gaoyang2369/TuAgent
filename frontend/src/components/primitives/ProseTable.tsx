import { displayDeviceText } from "../../lib/devices";
import { useState } from "react";
import type { TableHTMLAttributes } from "react";

export type ProseTableProps = TableHTMLAttributes<HTMLTableElement>;
export function ProseTable({ children, className = "", ...props }: ProseTableProps) {
  return <div className="ui-prose-table" role="region" aria-label={props["aria-label"] ?? "数据表格"} tabIndex={0}>
    <table {...props} className={className}>{children}</table>
  </div>;
}
export function isEvidenceReference(value: string): boolean {
  return /^[\w.-]+\/[\w.-]+\/(?:point|event|window|summary)\/\S+$/.test(value);
}
export interface EvidenceReferenceProps { value: string }
export function EvidenceReference({ value }: EvidenceReferenceProps) {
  const [status, setStatus] = useState("");
  if (!isEvidenceReference(value)) return <>{value}</>;
  const parts = value.split("/");
  return <span className="ui-reference-wrap"><button type="button" className="ui-reference"
    title={displayDeviceText(value)} aria-label={`复制引用 ${displayDeviceText(value)}`} onClick={async () => {
      try { await navigator.clipboard.writeText(value); setStatus("已复制"); }
      catch { setStatus("复制失败，请从完整预览中复制"); }
    }}>{displayDeviceText(parts[0])}/{parts[2]}/…/{parts.at(-1)}</button><span className="sr-only" role="status">{status}</span></span>;
}

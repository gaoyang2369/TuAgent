import { useState } from "react";
import { BookOpen, Clock3, Database, ChevronDown } from "lucide-react";
import type { Session, SessionChanges, Source, WindowMode, Scope } from "../api/types";
import type { LiveEvidence } from "../lib/liveEvidence";
import { Popover } from "./primitives";

export const toBeijingInput = (ms: number | null) =>
  ms == null ? "" : new Date(ms + 8 * 3600000).toISOString().slice(0, 16);
const presets = [[300, "5 分钟"], [3600, "1 小时"], [21600, "6 小时"], [86400, "24 小时"]] as const;
const scopes: { value: Scope; label: string }[] = [
  { value: "all", label: "全部可见手册" }, { value: "global", label: "全局手册" }, { value: "private", label: "我的私有手册" },
];
export default function SessionContext({ session, sources, disabled, onChange, inferred }: {
  session: Session; sources: Source[]; disabled: boolean; onChange: (data: SessionChanges) => void;
  inferred?: LiveEvidence["inferredTelemetry"];
}) {
  const [open, setOpen] = useState<string | null>(null);
  const [start, setStart] = useState(toBeijingInput(session.default_start_ms));
  const [end, setEnd] = useState(toBeijingInput(session.default_end_ms));
  const [rangeError, setRangeError] = useState("");
  const select = (changes: SessionChanges) => { onChange(changes); setOpen(null); };
  function range(a: string, b: string) {
    setStart(a); setEnd(b);
    if (!a || !b) return;
    const from = Date.parse(a + "+08:00"), to = Date.parse(b + "+08:00");
    if (!Number.isFinite(from) || !Number.isFinite(to) || to <= from || to - from > 604800000) {
      setRangeError("结束时间须晚于开始时间，跨度不超过七天"); return;
    }
    setRangeError("");
    onChange({ default_window_mode: "range", default_start_ms: from, default_end_ms: to });
  }
  function mode(value: WindowMode) {
    setRangeError("");
    if (value === "range") {
      const to = Date.now(), from = to - 3600000;
      setStart(toBeijingInput(from)); setEnd(toBeijingInput(to));
      onChange({ default_window_mode: value, default_start_ms: from, default_end_ms: to });
    } else onChange({ default_window_mode: value, ...(value === "last_seconds" ? { default_last_seconds: 3600 } : {}) });
  }
  const timeLabel = session.default_window_mode === "range" ? "固定区间" : session.default_window_mode === "none" ? "不限时间" :
    `最近 ${presets.find(([seconds]) => seconds === session.default_last_seconds)?.[1] ?? `${session.default_last_seconds} 秒`}`;
  return <div className="context-pill-bar" aria-label="诊断上下文">
    <Popover open={!disabled && open === "source"} onOpenChange={(value) => setOpen(value ? "source" : null)} className="context-popover"
      trigger={(props) => <button {...props} className="context-pill" disabled={disabled} aria-label="设备数据源">
        <Database size={14} /><span title={session.default_source || inferred?.tableName}>{session.default_source || (inferred ? `自动 · ${inferred.tableName}` : "自动识别设备")}</span><ChevronDown size={12} />
      </button>}>
      <div className="context-options" aria-label="选择设备数据源">
        {[{ table_name: "", description: "由问题指定设备" }, ...sources].map((source) => <button type="button" key={source.table_name}
          aria-pressed={(session.default_source || "") === source.table_name} disabled={disabled}
          onClick={() => select({ default_source: source.table_name || null })}>
          {source.description}{source.table_name && <small>{source.table_name}</small>}
        </button>)}
      </div>
    </Popover>
    <Popover open={!disabled && open === "time"} onOpenChange={(value) => setOpen(value ? "time" : null)} className="context-popover"
      trigger={(props) => <button {...props} className="context-pill" disabled={disabled} aria-label="时间窗口"><Clock3 size={14} /><span>{timeLabel}</span><ChevronDown size={12} /></button>}>
      <fieldset disabled={disabled} className="time-fields"><legend>时间窗口</legend>
        <div className="time-modes">{([["last_seconds", "相对时间"], ["range", "固定区间"], ["none", "不限时间"]] as const).map(([value, label]) =>
          <button type="button" key={value} aria-pressed={session.default_window_mode === value} onClick={() => mode(value)}>{label}</button>)}</div>
        {session.default_window_mode === "last_seconds" && <>
          <div className="time-presets">{presets.map(([seconds, label]) => <button type="button" key={seconds}
            aria-pressed={session.default_last_seconds === seconds} onClick={() => select({ default_window_mode: "last_seconds", default_last_seconds: seconds })}>{label}</button>)}</div>
          <label>自定义秒数<input key={session.default_last_seconds} type="number" required min={1} max={604800}
            defaultValue={session.default_last_seconds || 3600} onBlur={(event) => {
              if (event.target.reportValidity()) onChange({ default_last_seconds: Number(event.target.value) });
            }} /></label>
        </>}
        {session.default_window_mode === "range" && <>
          <label>开始（北京时间）<input type="datetime-local" value={start} onChange={(event) => range(event.target.value, end)} /></label>
          <label>结束（北京时间）<input type="datetime-local" value={end} onChange={(event) => range(start, event.target.value)} /></label>
          {rangeError && <small role="alert" className="red-text">{rangeError}</small>}
        </>}
      </fieldset>
    </Popover>
    <Popover open={!disabled && open === "scope"} onOpenChange={(value) => setOpen(value ? "scope" : null)} className="context-popover"
      trigger={(props) => <button {...props} className="context-pill" disabled={disabled} aria-label="手册检索范围"><BookOpen size={14} /><span>{scopes.find((scope) => scope.value === session.manual_scope)?.label}</span><ChevronDown size={12} /></button>}>
      <div className="context-options">{scopes.map((scope) => <button type="button" key={scope.value} disabled={disabled}
        aria-pressed={scope.value === session.manual_scope} onClick={() => select({ manual_scope: scope.value })}>{scope.label}</button>)}</div>
    </Popover>
  </div>;
}

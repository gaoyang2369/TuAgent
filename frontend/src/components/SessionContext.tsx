import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Database, ChevronDown, ExternalLink } from "lucide-react";
import type { Session, SessionChanges, Source } from "../api/types";
import { deviceDisplayName } from "../lib/devices";
import { Popover } from "./primitives";

export default function SessionContext({ session, sources, disabled, onChange }: {
  session: Pick<Session, "default_source">; sources: Source[]; disabled: boolean; onChange: (data: SessionChanges) => void;
}) {
  const [open, setOpen] = useState(false);
  useEffect(() => { if (disabled) setOpen(false); }, [disabled]);
  const select = (source: string | null) => { onChange({ default_source: source }); setOpen(false); };
  return <div className="context-pill-bar" aria-label="诊断上下文">
    <Popover open={!disabled && open} onOpenChange={setOpen} className="context-popover"
      trigger={(props) => <button {...props} className="context-pill" disabled={disabled} aria-label="目标设备">
        <Database size={14} /><span>{deviceDisplayName(session.default_source, sources) || "自动识别设备"}</span><ChevronDown size={12} />
      </button>}>
      <div className="context-options" aria-label="选择目标设备">
        <button type="button" aria-pressed={!session.default_source} disabled={disabled} onClick={() => select(null)}>由问题自动识别</button>
        {sources.map((source) => <button type="button" key={source.table_name}
          aria-pressed={session.default_source === source.table_name} disabled={disabled} onClick={() => select(source.table_name)}>
          {deviceDisplayName(source.table_name, sources)}<small>{source.device_id} · {source.model_series}</small>
        </button>)}
      </div>
    </Popover>
    {session.default_source && <Link className="context-monitor-link" to={`/monitor?device=${encodeURIComponent(session.default_source)}`} aria-label="查看实时数据" title="查看实时数据"><ExternalLink size={14} /><span>实时数据</span></Link>}
  </div>;
}

import { Tooltip } from "./primitives";
import { useState } from "react";
import { Archive, Check, Pencil, RotateCcw, X } from "lucide-react";
import type { Session, Source } from "../api/types";
import { deviceDisplayName, displayDeviceText } from "../lib/devices";
import { ActionMenu } from "./primitives";
import type { ActionMenuItem } from "./primitives/ActionMenu";

export type SessionAction = "reset" | "archive";
export function sessionActions(onManage: (action: SessionAction) => void): ActionMenuItem[] {
  return [
    { label: "重置会话", icon: <RotateCcw size={15} />, onSelect: () => onManage("reset") },
    { label: "归档会话", icon: <Archive size={15} />, onSelect: () => onManage("archive") },
  ];
}

const tokenFormat = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const shortTime = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const shortDate = new Intl.DateTimeFormat("zh-CN", { timeZone: "Asia/Shanghai", month: "numeric", day: "numeric" });
const dayMs = 86_400_000;
const beijingDay = (ms: number) => Math.floor((ms + 8 * 3600_000) / dayMs);

export default function SessionRows({ items, selected, sources, running, busy, onSelect, onRename, onManage }: {
  items: Session[]; selected: string; sources: Source[]; running: boolean; busy: boolean;
  onSelect: (id: string) => void; onRename: (id: string, title: string) => Promise<boolean>;
  onManage: (item: Session, action: SessionAction) => void;
}) {
  const [editing, setEditing] = useState<{ id: string; title: string } | null>(null);
  const today = beijingDay(Date.now());
  const rows = items.map((item) => {
    // Naive API datetimes are UTC, consistent with the other workspace dates.
    const stamp = Date.parse(/[zZ]|[+-]\d\d:\d\d$/.test(item.updated_at) ? item.updated_at : item.updated_at + "Z");
    const age = today - beijingDay(stamp);
    const group = age <= 0 ? "今天" : age < 7 ? "近 7 天" : "更早";
    const date = !Number.isFinite(stamp) ? "" : age <= 0 ? shortTime.format(stamp) : age < 7 ? `${age} 天前` : shortDate.format(stamp);
    const device = sources.find((source) => source.table_name === item.default_source)?.device_id || deviceDisplayName(item.default_source, sources);
    const tokens = item.total_tokens > 0 ? tokenFormat.format(item.total_tokens).toLowerCase() + " Token" : "";
    return { item, stamp, group, meta: [date, device, tokens].filter(Boolean).join(" · ") };
  }).sort((a, b) => (b.stamp || 0) - (a.stamp || 0));
  return ["今天", "近 7 天", "更早"].map((group) => {
    const members = rows.filter((row) => row.group === group);
    return members.length > 0 && <section key={group} aria-label={group} className="session-group">
      <h3>{group}</h3>
      {members.map(({ item, meta }) => {
        const title = displayDeviceText(item.title, sources);
        return <div key={item.id} className={`session-row ${selected === item.id ? "active" : ""}`}>
          {editing?.id === item.id ? <form className="session-row-rename"
            onBlur={(event) => {
              if (!busy && !event.currentTarget.contains(event.relatedTarget)) setEditing(null);
            }}
            onKeyDown={(event) => { if (!busy && event.key === "Escape") setEditing(null); }}
            onSubmit={async (event) => {
              event.preventDefault();
              const nextTitle = editing.title.trim();
              if (busy || !nextTitle) return;
              if (nextTitle === title.trim() || await onRename(item.id, nextTitle)) setEditing(null);
            }}>
            <input aria-label="侧栏会话标题" autoFocus maxLength={160} required value={editing.title} readOnly={busy}
              onFocus={(event) => event.target.select()} onChange={(event) => setEditing({ id: item.id, title: event.target.value })} />
            <Tooltip content="保存" side="top"><button type="submit" aria-label="保存会话标题" disabled={busy || !editing.title.trim()}
              onMouseDown={(event) => event.preventDefault()}><Check size={14} /></button></Tooltip>
            <Tooltip content="取消" side="top"><button type="button" aria-label="取消重命名" disabled={busy}
              onMouseDown={(event) => event.preventDefault()} onClick={() => setEditing(null)}><X size={14} /></button></Tooltip>
          </form> : <>
            <button className="session-item" aria-current={selected === item.id ? "page" : undefined}
              disabled={running && selected !== item.id} onClick={() => onSelect(item.id)}>
              <strong>{title}</strong>{meta && <small>{meta}</small>}
            </button>
            <ActionMenu aria-label={`${title}的操作`} disabled={busy || (running && selected === item.id)} items={[
              { label: "重命名会话", icon: <Pencil size={15} />, onSelect: () => setEditing({ id: item.id, title }) },
              ...sessionActions((action) => onManage(item, action)),
            ]} />
          </>}
        </div>;
      })}
    </section>;
  });
}

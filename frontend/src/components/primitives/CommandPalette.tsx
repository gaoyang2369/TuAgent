import { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Search, X } from "lucide-react";

export interface CommandItem {
  id: string;
  label: string;
  group?: string;
  keywords?: string;
  icon?: ReactNode;
  onSelect: () => void | Promise<void>;
}
export interface CommandPaletteProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  items: CommandItem[];
  loading?: boolean;
  error?: string;
}

export function CommandPalette(props: CommandPaletteProps) {
  const { open, onOpenChange } = props;
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing || event.repeat || event.altKey ||
        !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "k") return;
      // Keep other modal workflows (for example PDF upload) in control of focus.
      if (!open && document.querySelector("dialog[open]")) return;
      event.preventDefault();
      onOpenChange(!open);
    };
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, [open, onOpenChange]);
  return open ? <PaletteDialog {...props} /> : null;
}

function PaletteDialog({ items, onOpenChange, loading, error }: CommandPaletteProps) {
  const dialog = useRef<HTMLDialogElement>(null), input = useRef<HTMLInputElement>(null);
  const executing = useRef(false);
  const mounted = useRef(false);
  const [query, setQuery] = useState(""), [active, setActive] = useState(0);
  const [busy, setBusy] = useState(false), [failure, setFailure] = useState("");
  const listId = useId();
  const terms = query.trim().toLocaleLowerCase().split(/\s+/);
  const filtered = items.filter((item) => terms.every((term) =>
    `${item.label} ${item.group ?? ""} ${item.keywords ?? ""}`.toLocaleLowerCase().includes(term)));
  const selected = Math.min(active, Math.max(0, filtered.length - 1));
  useLayoutEffect(() => {
    const element = dialog.current!;
    const previous = document.activeElement;
    mounted.current = true;
    if (!element.open) element.showModal();
    input.current?.focus();
    return () => {
      mounted.current = false;
      if (element.open) element.close();
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, []);
  useEffect(() => {
    document.getElementById(`${listId}-${selected}`)?.scrollIntoView?.({ block: "nearest" });
  }, [listId, selected, query]);
  async function execute(item: CommandItem) {
    if (executing.current) return;
    executing.current = true;
    setBusy(true);
    setFailure("");
    try {
      await item.onSelect();
      if (mounted.current) onOpenChange(false);
    } catch (err) {
      if (mounted.current) setFailure(err instanceof Error ? err.message : "命令执行失败，请重试");
    } finally {
      executing.current = false;
      if (mounted.current) setBusy(false);
    }
  }
  return <dialog ref={dialog} className="command-palette" aria-label="快捷命令" aria-modal="true"
    onCancel={(event) => { event.preventDefault(); onOpenChange(false); }}
    onClose={(event) => { if (!event.currentTarget.open) onOpenChange(false); }}
    onClick={(event) => {
      if (event.target !== event.currentTarget) return;
      const rect = event.currentTarget.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) onOpenChange(false);
    }}>
    <div className="command-search">
      <Search size={18} aria-hidden="true" />
      <input ref={input} role="combobox" aria-label="搜索命令或会话" aria-autocomplete="list"
        aria-expanded="true" aria-controls={listId} aria-activedescendant={filtered.length ? `${listId}-${selected}` : undefined}
        placeholder="搜索命令或最近会话…" value={query} disabled={busy}
        onChange={(event) => { setQuery(event.target.value); setActive(0); }}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing) return;
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            if (filtered.length) setActive((selected + (event.key === "ArrowDown" ? 1 : -1) + filtered.length) % filtered.length);
          } else if (event.key === "Enter") {
            event.preventDefault();
            if (filtered[selected]) void execute(filtered[selected]);
          }
        }} />
      <button aria-label="关闭快捷命令" onClick={() => onOpenChange(false)}><X size={16} /></button>
    </div>
    <div id={listId} role="listbox" aria-label="命令列表" aria-busy={busy} className="command-results">
      {filtered.map((item, index) => <div key={item.id} id={`${listId}-${index}`} role="option"
        aria-selected={index === selected} aria-disabled={busy} className="command-option"
        onPointerMove={() => setActive(index)} onMouseDown={(event) => event.preventDefault()}
        onClick={() => void execute(item)}>
        {item.icon}<span>{item.label}</span><small>{item.group}</small>
      </div>)}
    </div>
    {!filtered.length && <p className="command-hint">没有匹配的命令或会话</p>}
    {(loading || busy) && <p className="command-hint" role="status">{busy ? "正在执行…" : "正在读取最近会话…"}</p>}
    {(failure || error) && <p className="command-error" role="alert">{failure || error}</p>}
    <footer className="command-hint">↑ ↓ 选择 <span>Enter 执行</span><span>Esc 关闭</span></footer>
  </dialog>;
}

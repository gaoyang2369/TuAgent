import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Ellipsis } from "lucide-react";
import { Popover } from "./Popover";

export type ActionMenuItem = { type: "separator" } | {
  type?: "item";
  label: string;
  icon?: ReactNode;
  danger?: boolean;
  disabled?: boolean;
  onSelect: () => void;
};
export interface ActionMenuProps {
  items: ActionMenuItem[];
  "aria-label"?: string;
  disabled?: boolean;
}
export function ActionMenu({ items, "aria-label": label = "更多操作", disabled }: ActionMenuProps) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const menu = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (open) menu.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
  }, [open]);
  return <Popover open={open && !disabled} onOpenChange={setOpen} align="end"
    trigger={(props) => <button {...props} ref={(node) => { props.ref.current = node; trigger.current = node; }}
      className="ui-action-trigger" aria-label={label} aria-haspopup="menu" disabled={disabled}
      onKeyDown={(event) => {
        if (event.key === "ArrowDown" || event.key === "ArrowUp") {
          event.preventDefault(); setOpen(true);
        }
      }}><Ellipsis size={16} aria-hidden="true" /></button>}>
    <div role="menu" aria-label={label} className="ui-option-list" ref={menu} onKeyDown={(event) => {
      const buttons = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
      const index = buttons.indexOf(document.activeElement as HTMLButtonElement);
      if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
        event.preventDefault();
        const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 :
          (index + (event.key === "ArrowDown" ? 1 : -1) + buttons.length) % buttons.length;
        buttons[next]?.focus();
      }
    }}>
      {items.map((item, index) => item.type === "separator" ? <div role="separator" className="ui-menu-separator" key={index} /> :
        <button type="button" role="menuitem" key={index} disabled={item.disabled}
          className={`ui-menu-item ${item.danger ? "is-danger" : ""}`} onClick={() => {
            setOpen(false); trigger.current?.focus(); item.onSelect();
          }}>{item.icon && <span aria-hidden="true">{item.icon}</span>}{item.label}</button>)}
    </div>
  </Popover>;
}

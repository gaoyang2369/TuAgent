import { useId, useState } from "react";
import { ChevronDown, Check } from "lucide-react";
import { Popover } from "./Popover";

export interface SelectOption {
  value: string;
  label: string;
  description?: string;
  disabled?: boolean;
}
export interface SelectProps {
  value: string;
  onChange: (value: string) => void;
  options: SelectOption[];
  placeholder?: string;
  "aria-label": string;
  disabled?: boolean;
  size?: "sm" | "md";
  className?: string;
  name?: string;
}

export function Select({ value, onChange, options, placeholder = "请选择",
  "aria-label": label, disabled = false, size = "md", className = "", name }: SelectProps) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const id = useId();
  const selected = options.findIndex((option) => option.value === value);
  const enabled = options.map((_, index) => index).filter((index) => !options[index].disabled);
  const changeOpen = (next: boolean) => {
    setOpen(next);
    if (next) setActive(enabled.includes(selected) ? selected : (enabled[0] ?? -1));
  };
  const choose = (index: number) => {
    if (!options[index] || options[index].disabled) return;
    onChange(options[index].value);
    setOpen(false);
  };
  return <>
    {name && <input type="hidden" name={name} value={value} disabled={disabled} />}
    <Popover open={open && !disabled} onOpenChange={changeOpen}
    trigger={(props) => <button {...props} className={`ui-select ui-select-${size} ${className}`}
      role="combobox" aria-haspopup="listbox" aria-label={label} disabled={disabled}
      aria-controls={open && !disabled ? id : undefined}
      aria-activedescendant={open && !disabled && enabled.includes(active) ? `${id}-${active}` : undefined}
      onKeyDown={(event) => {
        if (["ArrowDown", "ArrowUp"].includes(event.key)) {
          event.preventDefault();
          if (!open) {
            changeOpen(true);
            if (event.key === "ArrowUp" && !enabled.includes(selected)) setActive(enabled.at(-1) ?? -1);
          } else {
            const direction = event.key === "ArrowDown" ? 1 : -1;
            const next = enabled[(enabled.indexOf(active) + direction + enabled.length) % enabled.length] ?? -1;
            setActive(next);
            document.getElementById(`${id}-${next}`)?.scrollIntoView?.({ block: "nearest" });
          }
        } else if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          if (open) choose(active); else changeOpen(true);
        } else if (event.key === "Tab") setOpen(false);
      }}>
      <span className={selected < 0 ? "ui-placeholder" : undefined}>{options[selected]?.label ?? placeholder}</span>
      <ChevronDown size={15} aria-hidden="true" />
    </button>}>
    <div id={id} role="listbox" aria-label={label} className="ui-option-list">
      {options.map((option, index) => <div key={option.value} id={`${id}-${index}`}
        role="option" aria-selected={option.value === value} aria-disabled={option.disabled || undefined}
        className={`ui-option ${index === active ? "is-active" : ""}`}
        onPointerMove={() => { if (!option.disabled) setActive(index); }}
        onPointerDown={(event) => event.preventDefault()} onClick={() => choose(index)}>
        <span>{option.label}{option.description && <small>{option.description}</small>}</span>
        {option.value === value && <Check size={14} aria-hidden="true" />}
      </div>)}
      {!options.length && <div className="ui-placeholder">暂无选项</div>}
    </div>
  </Popover></>;
}

import { useCallback, useId, useLayoutEffect, useRef, useState } from "react";
import type { ButtonHTMLAttributes, ReactNode, RefObject } from "react";
import { createPortal } from "react-dom";

export interface PopoverTriggerProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  ref: RefObject<HTMLButtonElement | null>;
}
export interface PopoverProps {
  trigger: (props: PopoverTriggerProps) => ReactNode;
  children: ReactNode;
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  id?: string;
  className?: string;
  align?: "start" | "end";
}

export function Popover({ trigger, children, open, defaultOpen = false, onOpenChange,
  id, className = "", align = "start" }: PopoverProps) {
  const generatedId = useId();
  const panelId = id ?? generatedId;
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  const isOpen = open ?? internalOpen;
  const anchor = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const change = useCallback((next: boolean) => {
    if (open === undefined) setInternalOpen(next);
    onOpenChange?.(next);
  }, [open, onOpenChange]);

  useLayoutEffect(() => {
    if (!isOpen) return;
    const position = () => {
      if (!anchor.current || !panel.current) return;
      const rect = anchor.current.getBoundingClientRect();
      const node = panel.current;
      const margin = 8;
      const viewport = window.visualViewport;
      const left = viewport?.offsetLeft ?? 0;
      const top = viewport?.offsetTop ?? 0;
      const width = viewport?.width ?? window.innerWidth;
      const height = viewport?.height ?? window.innerHeight;
      node.style.maxWidth = `${Math.max(0, width - margin * 2)}px`;
      const below = Math.max(0, top + height - rect.bottom - margin * 2);
      const above = Math.max(0, rect.top - top - margin * 2);
      const flip = node.scrollHeight > below && above > below;
      node.style.maxHeight = `${flip ? above : below}px`;
      const x = align === "end" ? rect.right - node.offsetWidth : rect.left;
      node.style.left = `${Math.max(left + margin, Math.min(x, left + width - node.offsetWidth - margin))}px`;
      const y = flip ? rect.top - node.offsetHeight - margin : rect.bottom + margin;
      node.style.top = `${Math.max(top + margin, Math.min(y, top + height - node.offsetHeight - margin))}px`;
    };
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !anchor.current?.contains(event.target) &&
        !panel.current?.contains(event.target)) change(false);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        change(false);
        anchor.current?.focus();
      }
    };
    const focusOutside = (event: FocusEvent) => {
      if (event.target instanceof Node && !anchor.current?.contains(event.target) &&
        !panel.current?.contains(event.target)) change(false);
    };
    position();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(position);
    if (anchor.current) observer?.observe(anchor.current);
    if (panel.current) observer?.observe(panel.current);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    window.visualViewport?.addEventListener("resize", position);
    window.visualViewport?.addEventListener("scroll", position);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    document.addEventListener("focusin", focusOutside);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
      window.visualViewport?.removeEventListener("resize", position);
      window.visualViewport?.removeEventListener("scroll", position);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
      document.removeEventListener("focusin", focusOutside);
    };
  }, [isOpen, change, align]);

  return <>
    {trigger({ ref: anchor, type: "button", "aria-expanded": isOpen,
      "aria-controls": isOpen ? panelId : undefined, onClick: () => change(!isOpen) })}
    {isOpen && createPortal(
      <div ref={panel} id={panelId} className={`ui-popover ${className}`}>{children}</div>,
      anchor.current?.closest("dialog") ?? document.body,
    )}
  </>;
}

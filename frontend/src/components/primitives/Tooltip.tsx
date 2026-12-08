import { cloneElement, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { HTMLAttributes, ReactElement, ReactNode } from "react";
import { createPortal } from "react-dom";

type Side = "top" | "bottom" | "right" | "left";
export interface TooltipProps {
  content: ReactNode;
  shortcut?: string;
  side?: Side;
  delayMs?: number;
  disabled?: boolean;
  children: ReactElement<Record<string, unknown>>;
}

const opposite: Record<Side, Side> = { top: "bottom", bottom: "top", left: "right", right: "left" };
const clamp = (n: number, min: number, max: number) => Math.max(min, Math.min(n, max));

export function Tooltip({ content, shortcut, side = "top", delayMs = 140, disabled, children }: TooltipProps) {
  const id = useId();
  const panel = useRef<HTMLDivElement>(null);
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [open, setOpen] = useState(false);
  const pointerFocus = useRef(false);
  const props: HTMLAttributes<HTMLElement> = children.props;
  const close = () => { setAnchor(null); setOpen(false); };
  useEffect(() => {
    if (disabled) { close(); return; }
    if (!anchor) return;
    const timer = window.setTimeout(() => setOpen(true), delayMs);
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    document.addEventListener("keydown", escape);
    document.addEventListener("pointerdown", close, true);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("keydown", escape);
      document.removeEventListener("pointerdown", close, true);
    };
  }, [anchor, delayMs, disabled]);

  const visible = open && !!anchor && !disabled;
  useLayoutEffect(() => {
    const node = panel.current;
    if (!visible || !anchor || !node) return;
    const viewport = window.visualViewport;
    const position = () => {
      const rect = anchor.getBoundingClientRect();
      const x0 = viewport?.offsetLeft ?? 0, y0 = viewport?.offsetTop ?? 0;
      const width = viewport?.width ?? window.innerWidth, height = viewport?.height ?? window.innerHeight;
      const pad = 8, gap = 9;
      const space = { left: rect.left - x0, right: x0 + width - rect.right,
        top: rect.top - y0, bottom: y0 + height - rect.bottom };
      let placement: Side = side === "right" && width <= 700 ? "bottom" : side;
      node.style.maxWidth = `min(260px, ${Math.max(0, width - 2 * pad)}px)`;
      const w = node.offsetWidth, h = node.offsetHeight;
      const needed = placement === "left" || placement === "right" ? w : h;
      if (space[placement] < needed + gap + pad && space[opposite[placement]] > space[placement]) placement = opposite[placement];
      const cx = rect.left + rect.width / 2, cy = rect.top + rect.height / 2;
      const x = clamp(placement === "left" ? rect.left - w - gap : placement === "right" ? rect.right + gap : cx - w / 2,
        x0 + pad, x0 + width - w - pad);
      const y = clamp(placement === "top" ? rect.top - h - gap : placement === "bottom" ? rect.bottom + gap : cy - h / 2,
        y0 + pad, y0 + height - h - pad);
      node.style.left = `${x}px`; node.style.top = `${y}px`;
      node.style.setProperty("--arrow-x", `${clamp(cx - x, 8, w - 8)}px`);
      node.style.setProperty("--arrow-y", `${clamp(cy - y, 8, h - 8)}px`);
      node.dataset.side = placement;
    };
    position();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(position);
    observer?.observe(anchor); observer?.observe(node);
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    viewport?.addEventListener("resize", position);
    viewport?.addEventListener("scroll", position);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
      viewport?.removeEventListener("resize", position);
      viewport?.removeEventListener("scroll", position);
    };
  }, [anchor, visible, side]);

  const handlers: HTMLAttributes<HTMLElement> = {
    title: undefined,
    "aria-describedby": [props["aria-describedby"], visible && id].filter(Boolean).join(" ") || undefined,
    onPointerEnter(event) {
      props.onPointerEnter?.(event);
      if (!disabled && event.pointerType !== "touch") setAnchor(event.currentTarget);
    },
    onPointerLeave(event) { props.onPointerLeave?.(event); close(); },
    onPointerDown(event) { pointerFocus.current = true; close(); props.onPointerDown?.(event); },
    onClick(event) { close(); props.onClick?.(event); },
    onFocus(event) {
      props.onFocus?.(event);
      if (!disabled && !pointerFocus.current && event.currentTarget.matches(":focus-visible")) setAnchor(event.currentTarget);
    },
    onBlur(event) { pointerFocus.current = false; close(); props.onBlur?.(event); },
  };
  return <>
    {cloneElement(children, { ...handlers })}
    {visible && createPortal(<div id={id} role="tooltip" ref={panel} className="ui-tooltip">
      {content}{shortcut && <kbd>{shortcut}</kbd>}
    </div>, anchor.closest("dialog") ?? document.body)}
  </>;
}

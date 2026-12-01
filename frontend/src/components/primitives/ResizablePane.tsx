import { useEffect, useId, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";

export interface ResizablePaneProps {
  children: ReactNode;
  right: ReactNode;
  rightVisible?: boolean;
  minRightWidth?: number;
  maxRightWidth?: number;
  defaultRightWidth?: number;
  storageKey?: string;
}
export function ResizablePane({ children, right, rightVisible = true, minRightWidth = 340,
  maxRightWidth = 640, defaultRightWidth = 420, storageKey }: ResizablePaneProps) {
  const container = useRef<HTMLDivElement>(null);
  const drag = useRef<{ pointer: number; x: number; width: number } | null>(null);
  const [dragging, setDragging] = useState(false);
  const [available, setAvailable] = useState<number | null>(null);
  const id = useId();
  const maximum = Math.max(0, Math.min(maxRightWidth, available ?? maxRightWidth));
  const minimum = Math.min(Math.max(0, minRightWidth), maximum);
  const clamp = (value: number) => Math.min(maximum, Math.max(minimum, value));
  const [width, setWidth] = useState(() => {
    try {
      const stored = storageKey ? localStorage.getItem(storageKey) : null;
      const parsed = stored === null ? NaN : Number(stored);
      return Number.isFinite(parsed) ? parsed : defaultRightWidth;
    } catch { return defaultRightWidth; }
  });
  const displayed = clamp(width);
  const update = (next: number) => {
    const value = clamp(next);
    setWidth(value);
    try { if (storageKey) localStorage.setItem(storageKey, String(value)); } catch { /* Storage may be unavailable. */ }
  };
  useEffect(() => {
    if (!rightVisible) { drag.current = null; setDragging(false); }
  }, [rightVisible]);
  useEffect(() => {
    const measure = () => {
      if (container.current) {
        const total = container.current.clientWidth;
        // On narrow containers relax the right minimum before losing the main pane.
        setAvailable(Math.max(0, total - Math.min(240, total / 2) - 1));
      }
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    if (container.current) observer?.observe(container.current);
    window.addEventListener("resize", measure);
    return () => { observer?.disconnect(); window.removeEventListener("resize", measure); };
  }, []);
  return <div ref={container} className={`ui-split ${dragging ? "is-dragging" : ""}`}
    style={{ "--pane-width": `${rightVisible ? displayed : 0}px` } as CSSProperties}>
    <div className="ui-split-main">{children}</div>
    {rightVisible && <div role="separator" tabIndex={0} aria-label="调整分析面板宽度"
      aria-orientation="vertical" aria-controls={id} aria-valuemin={minimum} aria-valuemax={maximum}
      aria-valuenow={displayed} className="ui-split-handle"
      onDoubleClick={() => update(defaultRightWidth)}
      onKeyDown={(event) => {
        if (["ArrowLeft", "ArrowRight", "Home", "End", "Enter"].includes(event.key)) {
          event.preventDefault();
          update(event.key === "Home" ? minimum : event.key === "End" ? maximum :
            event.key === "Enter" ? defaultRightWidth : displayed + (event.key === "ArrowLeft" ? 16 : -16));
        }
      }} onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault(); event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { pointer: event.pointerId, x: event.clientX, width: displayed }; setDragging(true);
      }} onPointerMove={(event) => {
        if (drag.current?.pointer === event.pointerId) update(drag.current.width + drag.current.x - event.clientX);
      }} onPointerUp={(event) => {
        if (drag.current?.pointer === event.pointerId) {
          event.currentTarget.releasePointerCapture(event.pointerId); drag.current = null; setDragging(false);
        }
      }} onLostPointerCapture={() => { drag.current = null; setDragging(false); }}
      onPointerCancel={() => { drag.current = null; setDragging(false); }} />}
    <div id={id} className="ui-split-right" inert={!rightVisible} aria-hidden={!rightVisible}>{right}</div>
  </div>;
}

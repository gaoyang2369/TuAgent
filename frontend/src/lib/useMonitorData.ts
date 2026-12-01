import { useCallback, useEffect, useRef, useState } from "react";
import { telemetryApi } from "../api/telemetry";
import type { Health, Series, TelemetryEvent, TelemetryEvents } from "../api/types";
import { eventFingerprint, eventStart, isTrigger, MONITOR_WINDOWS, type MonitorWindow } from "./telemetrySignals";

export interface MonitorData { series?: Series; events?: TelemetryEvents; health?: Health }
type Window = { start_ms: number; end_ms: number };
type Summary = { health: Health; events?: TelemetryEvents; window: Window };
export function useMonitorData({ table, windowName, fields, range, live, visible }: {
  table: string; windowName: MonitorWindow; fields: string[];
  range: { start_ms: number; end_ms: number } | null; live: boolean; visible: boolean;
}) {
  const [data, setData] = useState<MonitorData>({});
  const [error, setError] = useState(false), [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false), [notice, setNotice] = useState<TelemetryEvent[]>([]);
  const [completed, setCompleted] = useState(0);
  const request = useRef<AbortController | null>(null), failures = useRef(0);
  const summary = useRef<{ controller: AbortController; window: Window; promise: Promise<Summary> } | null>(null);
  const cachedSummary = useRef<Summary | null>(null);
  const seen = useRef<Set<string> | null>(null);
  const liveRef = useRef(live); liveRef.current = live;
  const previousVisible = useRef(visible), loaded = useRef(false);
  const short = !!range || MONITOR_WINDOWS[windowName] <= 3600;
  const fieldKey = fields.join(",");
  const fieldsRef = useRef(fieldKey); fieldsRef.current = fieldKey;
  const previousFields = useRef(fieldKey), fieldsDirty = useRef(false);
  const start = range?.start_ms, end = range?.end_ms;
  const load = useCallback(async (seriesOnly = false) => {
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    setLoading(true);
    try {
      if (!seriesOnly) { summary.current?.controller.abort(); summary.current = null; }
      if (!summary.current) {
        const ctrl = new AbortController();
        const now = Date.now();
        const window = seriesOnly && cachedSummary.current ? cachedSummary.current.window : start !== undefined && end !== undefined ? { start_ms: start, end_ms: end } : { start_ms: now - MONITOR_WINDOWS[windowName] * 1000, end_ms: now };
        summary.current = { controller: ctrl, window, promise: seriesOnly && cachedSummary.current ? Promise.resolve(cachedSummary.current) : Promise.all([
          telemetryApi.health(table, window, ctrl.signal),
          windowName !== "7d" || short ? telemetryApi.events(table, window, "all", ctrl.signal) : Promise.resolve(undefined),
        ]).then(([health, events]) => ({ health, events, window })) };
      }
      const current = summary.current;
      // Reuse even an in-flight summary on a preset change, so only series is replaced.
      const [info, series] = await Promise.all([
        current.promise,
        short ? telemetryApi.series(table, [...fieldsRef.current.split(","), "status"], current.window, controller.signal, start !== undefined ? 2000 : 500) : Promise.resolve(undefined),
      ]);
      const { health, events } = info;
      if (controller.signal.aborted) return;
      cachedSummary.current = info; fieldsDirty.current = false;
      failures.current = 0; loaded.current = true; setFailed(false); setError(false); setData({ health, series, events });
      if (short && events) {
        const triggers = events.events.filter(isTrigger);
        const current = new Set(triggers.map((event) => eventFingerprint(table, event)));
        if (seen.current && liveRef.current) {
          const fresh = triggers.filter((event) => !seen.current!.has(eventFingerprint(table, event)));
          if (fresh.length) setNotice((previous) => [...fresh, ...previous].filter((event, index, all) => all.findIndex((other) => eventFingerprint(table, other) === eventFingerprint(table, event)) === index).sort((a, b) => eventStart(b) - eventStart(a)));
        }
        // Keep the current window plus previously seen fingerprints; bound to a day of events.
        seen.current = new Set([...(seen.current ?? []), ...current].slice(-10000));
      }
    } catch {
      if (controller.signal.aborted) return;
      failures.current++; setError(true);
      if (failures.current >= 3) setFailed(true);
    } finally { if (!controller.signal.aborted) { setLoading(false); setCompleted((value) => value + 1); } }
  }, [table, windowName, start, end, short]);
  const cancel = useCallback(() => {
    request.current?.abort(); summary.current?.controller.abort(); summary.current = null; setLoading(false);
  }, []);
  useEffect(() => {
    setData({}); setNotice([]); seen.current = null; failures.current = 0; loaded.current = false; setFailed(false);
    cachedSummary.current = null;
    if (document.visibilityState !== "hidden") void load();
    return cancel;
  }, [load, cancel]);
  useEffect(() => {
    if (fieldKey === previousFields.current) return;
    previousFields.current = fieldKey; fieldsDirty.current = true;
    if (visible && short) void load(true);
  }, [fieldKey, load, visible, short]);
  useEffect(() => {
    if (visible === previousVisible.current) return;
    previousVisible.current = visible;
    if (!visible) cancel();
    else if ((!loaded.current || liveRef.current || fieldsDirty.current) && failures.current < 3) void load(!liveRef.current && fieldsDirty.current);
  }, [load, visible, cancel]);
  useEffect(() => {
    if (!live || !visible || failed || loading) return;
    // Re-arm only after settlement; a response taking >6s must never abort itself.
    const timer = setTimeout(() => { void load(); }, 6000);
    return () => clearTimeout(timer);
  }, [load, live, visible, failed, loading, completed]);
  const refresh = useCallback(() => { failures.current = 0; setFailed(false); if (visible) void load(); }, [load, visible]);
  return { ...data, error, loading, failed, notice, dismiss: () => setNotice([]), refresh, cancel };
}

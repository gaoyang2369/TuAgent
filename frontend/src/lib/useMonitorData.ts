import { useCallback, useEffect, useRef, useState } from "react";
import { telemetryApi } from "../api/telemetry";
import type { Health, Series, TelemetryEvent, TelemetryEvents } from "../api/types";
import { eventFingerprint, eventStart, isTrigger, MONITOR_WINDOWS, type MonitorWindow } from "./telemetrySignals";

export interface MonitorData { series?: Series; events?: TelemetryEvents; health?: Health }
export function useMonitorData({ table, windowName, fields, range, live, visible }: {
  table: string; windowName: MonitorWindow; fields: string[];
  range: { start_ms: number; end_ms: number } | null; live: boolean; visible: boolean;
}) {
  const [data, setData] = useState<MonitorData>({});
  const [error, setError] = useState(false), [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false), [notice, setNotice] = useState<TelemetryEvent[]>([]);
  const request = useRef<AbortController | null>(null), failures = useRef(0);
  const seen = useRef<Set<string> | null>(null);
  const liveRef = useRef(live); liveRef.current = live;
  const previousVisible = useRef(visible), loaded = useRef(false);
  const short = !!range || MONITOR_WINDOWS[windowName] <= 3600;
  const fieldKey = fields.join(",");
  const start = range?.start_ms, end = range?.end_ms;
  const load = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController(); request.current = controller;
    const now = Date.now();
    const window = start !== undefined && end !== undefined ? { start_ms: start, end_ms: end } : { start_ms: now - MONITOR_WINDOWS[windowName] * 1000, end_ms: now };
    setLoading(true);
    try {
      const [health, series, events] = await Promise.all([
        telemetryApi.health(table, window, controller.signal),
        short ? telemetryApi.series(table, [...fieldKey.split(","), "status"], window, controller.signal) : Promise.resolve(undefined),
        windowName !== "7d" || short ? telemetryApi.events(table, window, "all", controller.signal) : Promise.resolve(undefined),
      ]);
      if (controller.signal.aborted) return;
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
    } finally { if (!controller.signal.aborted) setLoading(false); }
  }, [table, windowName, fieldKey, start, end, short]);
  useEffect(() => {
    setData({}); setNotice([]); seen.current = null; failures.current = 0; loaded.current = false; setFailed(false);
    if (document.visibilityState !== "hidden") void load();
    return () => request.current?.abort();
  }, [load]);
  useEffect(() => {
    if (visible === previousVisible.current) return;
    previousVisible.current = visible;
    if (!visible) { request.current?.abort(); setLoading(false); }
    else if ((!loaded.current || liveRef.current) && failures.current < 3) void load();
  }, [load, visible]);
  useEffect(() => {
    if (!live || !visible || failed) return;
    const timer = setInterval(() => { void load(); }, 6000);
    return () => clearInterval(timer);
  }, [load, live, visible, failed]);
  const refresh = useCallback(() => { failures.current = 0; setFailed(false); if (visible) void load(); }, [load, visible]);
  const cancel = useCallback(() => { request.current?.abort(); setLoading(false); }, []);
  return { ...data, error, loading, failed, notice, dismiss: () => setNotice([]), refresh, cancel };
}

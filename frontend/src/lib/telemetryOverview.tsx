import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { telemetryApi } from "../api/telemetry";
import type { TelemetryOverview } from "../api/types";
import { usePageVisible } from "./usePageVisible";

interface OverviewState { data?: TelemetryOverview; error: boolean; failures: number; refresh: () => void }
const OverviewContext = createContext<OverviewState>({ error: false, failures: 0, refresh: () => {} });
export function useTelemetryOverview() { return useContext(OverviewContext); }
export function telemetryBadge(data?: TelemetryOverview, error = false) {
  if (error) return null;
  if (data?.items.some((item) => item.active_fault)) return "fault";
  return data?.items.some((item) => item.active_alarm) ? "warn" : null;
}
export function TelemetryOverviewProvider({ children }: { children: ReactNode }) {
  const location = useLocation(), visible = usePageVisible();
  const interval = location.pathname === "/monitor" ? 5000 : 15000;
  const [state, setState] = useState<Omit<OverviewState, "refresh">>({ error: false, failures: 0 });
  const failures = useRef(0), request = useRef<AbortController | null>(null);
  const load = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    try {
      const data = await telemetryApi.overview(controller.signal);
      if (controller.signal.aborted) return;
      failures.current = 0;
      setState({ data, error: false, failures: 0 });
    } catch {
      if (controller.signal.aborted) return;
      failures.current++;
      setState((value) => ({ ...value, error: true, failures: failures.current }));
    }
  }, []);
  const refresh = useCallback(() => { failures.current = 0; if (document.visibilityState !== "hidden") void load(); }, [load]);
  useEffect(() => {
    if (!visible) return;
    if (interval === 15000 || failures.current < 3) void load();
    const timer = setInterval(() => { if (interval === 15000 || failures.current < 3) void load(); }, interval);
    return () => { clearInterval(timer); request.current?.abort(); };
  }, [visible, interval, load]);
  return <OverviewContext.Provider value={{ ...state, refresh }}>{children}</OverviewContext.Provider>;
}

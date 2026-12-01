import { api, query } from "./client";
import type { CodeField, Health, Series, Signal, Source, TelemetryEvents, TelemetryOverview, TimeWindow } from "./types";
const path = (table: string) =>
  `/telemetry/sources/${encodeURIComponent(table)}`;
export const telemetryApi = {
  overview: (signal?: AbortSignal, summaryWindowSeconds = 3600) =>
    api<TelemetryOverview>("/telemetry/overview" + query({ summary_window_seconds: summaryWindowSeconds }), { signal }),
  events: async (table: string, window: TimeWindow, codeField: CodeField | "all" = "fault_code", signal?: AbortSignal) => {
    const result = await api<TelemetryEvents>(path(table) + "/events" + query({ ...window, code_field: codeField }), { signal });
    return { ...result, events: result.events.map((event) => ({ ...event, code_field: event.code_field ?? codeField as CodeField })) };
  },
  sources: () => api<{ items: Source[] }>("/telemetry/sources"),
  metadata: (table: string) =>
    api<{ fields: Signal[] }>(path(table) + "/metadata"),
  series: (table: string, fields: string[], window: TimeWindow, signal?: AbortSignal, maxPoints = 500) =>
    api<Series>(
      path(table) +
        "/series" +
        query({ ...window, fields: fields.join(","), max_points: maxPoints }),
      { signal },
    ),
  health: (table: string, window: TimeWindow, signal?: AbortSignal) =>
    api<Health>(path(table) + "/health" + query(window), { signal }),
};

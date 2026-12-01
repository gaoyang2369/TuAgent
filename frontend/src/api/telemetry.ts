import { api, query } from "./client";
import type { Health, Series, Signal, Source, TimeWindow } from "./types";
const path = (table: string) =>
  `/telemetry/sources/${encodeURIComponent(table)}`;
export const telemetryApi = {
  sources: () => api<{ items: Source[] }>("/telemetry/sources"),
  metadata: (table: string) =>
    api<{ fields: Signal[] }>(path(table) + "/metadata"),
  series: (table: string, fields: string[], window: TimeWindow) =>
    api<Series>(
      path(table) +
        "/series" +
        query({ ...window, fields: fields.join(","), max_points: 500 }),
    ),
  health: (table: string, window: TimeWindow) =>
    api<Health>(path(table) + "/health" + query(window)),
};

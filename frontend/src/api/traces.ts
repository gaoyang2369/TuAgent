import { api, query } from "./client";
import type { Page, Trace, TraceDetail, Usage } from "./types";
export const tracesApi = {
  list: (page = 1, sessionId?: string) =>
    api<Page<Trace> & { usage: Usage }>(
      "/traces" + query({ page, page_size: 100, session_id: sessionId }),
    ),
  get: (id: string) => api<TraceDetail>(`/runs/${id}/trace`),
};
export function sessionTraces(sessionId: string, page = 1) {
  return tracesApi.list(page, sessionId);
}

import { api, query } from "./client";
import type { Page, Trace, TraceDetail, Usage } from "./types";
export const tracesApi = {
  list: (page = 1) =>
    api<Page<Trace> & { usage: Usage }>(
      "/traces" + query({ page, page_size: 100 }),
    ),
  get: (id: string) => api<TraceDetail>(`/runs/${id}/trace`),
};
export async function sessionTraces(sessionId: string) {
  const matches: Trace[] = [];
  for (let page = 1; ; page++) {
    const result = await tracesApi.list(page);
    matches.push(
      ...result.items.filter((trace) => trace.session_id === sessionId),
    );
    if (page * result.page_size >= result.total) return matches;
  }
}

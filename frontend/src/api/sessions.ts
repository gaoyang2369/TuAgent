import { api, json, query } from "./client";
import type { HistoryPage, Page, Session, SessionChanges, SessionDetail, TraceDetail } from "./types";
export const sessionsApi = {
  list: (q = "", page = 1) =>
    api<Page<Session>>("/sessions" + query({ q, page })),
  get: (id: string, signal?: AbortSignal) => api<SessionDetail>(`/sessions/${id}`, { signal }),
  history: (id: string, cursor: { before?: string | null; after?: string | null } = {}, signal?: AbortSignal) =>
    api<HistoryPage>(`/sessions/${id}` + query({ turns: 10, ...cursor }), { signal }),
  create: (data: SessionChanges = {}) =>
    api<Session>("/sessions", json("POST", data)),
  update: (id: string, data: SessionChanges) =>
    api<Session>(`/sessions/${id}`, json("PATCH", data)),
  reset: (id: string) => api<Session>(`/sessions/${id}/reset`, json("POST")),
  delete: (id: string) => api<void>(`/sessions/${id}`, json("DELETE")),
  trace: (id: string, signal?: AbortSignal) =>
    api<Pick<TraceDetail, "run_id" | "session_id" | "status">>(`/runs/${encodeURIComponent(id)}/trace`, { signal }),
  abort: (id: string) => api<unknown>(`/runs/${id}/abort`, json("POST")),
};

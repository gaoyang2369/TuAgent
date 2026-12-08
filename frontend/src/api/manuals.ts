import { api, json, query } from "./client";
import type { Job, Manual, ManualInspectResult, Page, ResolvedManual } from "./types";
export const manualsApi = {
  list: (params: {
    page?: number;
    page_size?: number;
    q?: string;
    scope?: string;
    status?: string;
    device_series?: string;
  }) => api<Page<Manual>>("/manuals" + query(params)),
  get: (id: string) => api<Manual>(`/manuals/${id}`),
  resolve: (document_number: string, edition = "") =>
    api<{ items: ResolvedManual[] }>("/manuals/resolve" + query({ document_number, edition })),
  inspect: (file: File, signal?: AbortSignal) => {
    const body = new FormData();
    body.set("file", file);
    return api<ManualInspectResult>("/manuals/inspect", { method: "POST", body, signal });
  },
  jobs: (id: string) => api<{ items: Job[] }>(`/manuals/${id}/jobs`),
  upload: (data: FormData) =>
    api<{ manual_id: string; job_id: string; manual: Manual; job: Job }>(
      "/manuals/upload",
      { method: "POST", body: data },
    ),
  rebuild: (id: string, build_vectors = true) =>
    api<{ manual: Manual; job: Job }>(
      `/manuals/${id}/rebuild` + query({ build_vectors }),
      json("POST"),
    ),
  delete: (id: string) => api<void>(`/manuals/${id}`, json("DELETE")),
};
export async function resolveManuals(document_number: string, edition: string) {
  const { items } = await manualsApi.resolve(document_number, edition);
  const ready = items.filter((item) => item.status === "ready");
  return ready.length ? ready : items;
}

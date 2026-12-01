import { api, json, query } from "./client";
import type { Job, Manual, Page } from "./types";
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
  let page = 1;
  const matches: Manual[] = [];
  while (true) {
    const result = await manualsApi.list({
      q: document_number,
      page,
      page_size: 100,
    });
    matches.push(...result.items.filter(
      (item) =>
        item.document_number === document_number && (!edition || item.edition === edition),
    ));
    if (page * result.page_size >= result.total) {
      const ready = matches.filter((item) => item.status === "ready");
      return ready.length ? ready : matches;
    }
    page++;
  }
}
export async function resolveManual(document_number: string, edition: string) {
  const matches = await resolveManuals(document_number, edition);
  if (matches.length > 1 && !edition) throw new Error("此文档有多个可见版次，请选择引用版次后预览。");
  return matches[0] ?? null;
}

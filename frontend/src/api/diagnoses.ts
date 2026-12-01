import { api, downloadFile, json, query } from "./client";
import type { DiagnosisDetail, DiagnosisSummary, Page, Subject } from "./types";
export const diagnosesApi = {
  list: (params: {
    page?: number;
    q?: string;
    table_name?: string;
    primary_code?: string;
    subject_type?: Subject | "";
  }) => api<Page<DiagnosisSummary>>("/diagnoses" + query(params)),
  get: (id: string) => api<DiagnosisDetail>(`/diagnoses/${id}`),
  delete: (id: string) => api<void>(`/diagnoses/${id}`, json("DELETE")),
  export: (id: string) =>
    downloadFile(`/diagnoses/${id}/export?format=markdown`, `${id}.md`),
};

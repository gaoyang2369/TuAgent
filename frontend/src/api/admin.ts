import { api, json, query } from "./client";
import type { DailyUsageSummary, Overview, QuotaPatch, Role, User, UserPage, UserQuotaSummary } from "./types";
export const adminApi = {
  overview: () => api<Overview>("/admin/overview"),
  users: (q = "", page = 1) =>
    api<UserPage>("/admin/users" + query({ q, page })),
  updateUserQuota: (id: string, data: QuotaPatch) =>
    api<UserQuotaSummary>(`/admin/users/${id}/quota`, json("PATCH", data)),
  usageSummary: (day?: string) =>
    api<DailyUsageSummary>("/admin/usage/summary" + query({ day })),
  updateUserDevices: (id: string, tableNames: string[]) =>
    api<{ user_id: string; assigned_devices: string[] }>(
      `/admin/users/${id}/devices`, json("PUT", { table_names: tableNames }),
    ),
  update: (id: string, data: { role?: Role; is_active?: boolean }) =>
    api<User>(`/admin/users/${id}`, json("PATCH", data)),
};

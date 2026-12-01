import { api, json, query } from "./client";
import type { Overview, Page, Role, User } from "./types";
export const adminApi = {
  overview: () => api<Overview>("/admin/overview"),
  users: (q = "", page = 1) =>
    api<Page<User>>("/admin/users" + query({ q, page })),
  update: (id: string, data: { role?: Role; is_active?: boolean }) =>
    api<User>(`/admin/users/${id}`, json("PATCH", data)),
};

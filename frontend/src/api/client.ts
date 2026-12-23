import { useAuth } from "../store/auth";
import type { TokenPair } from "./types";
export const API_BASE =
  (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "") + "/api/v1";
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public request_id?: string,
    public runId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}
export async function responseError(response: Response): Promise<ApiError> {
  const data = await response.json().catch(() => null);
  return new ApiError(
    response.status,
    data?.error?.code || "HTTP_ERROR",
    data?.error?.message || `请求失败（${response.status}）`,
    data?.error?.request_id ||
      response.headers.get("X-Request-Id") ||
      undefined,
    data?.error?.details?.run_id,
  );
}
let refreshFlight: Promise<void> | null = null;
export async function refreshAccessToken(
  staleToken: string | null,
): Promise<void> {
  if (useAuth.getState().accessToken !== staleToken) return;
  if (!refreshFlight) {
    const refreshToken = useAuth.getState().refreshToken;
    refreshFlight = (async () => {
      try {
        if (!refreshToken)
          throw new ApiError(401, "UNAUTHORIZED", "登录已失效，请重新登录");
        const response = await fetch(`${API_BASE}/auth/refresh`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!response.ok) throw await responseError(response);
        const pair: TokenPair = await response.json();
        // A logout or a new login must not be undone by an old in-flight refresh.
        if (useAuth.getState().refreshToken === refreshToken)
          useAuth.getState().setTokens(pair);
      } catch (error) {
        if (useAuth.getState().refreshToken === refreshToken)
          useAuth.getState().clear();
        throw error;
      }
    })().finally(() => {
      refreshFlight = null;
    });
  }
  await refreshFlight;
}
export async function request(
  path: string,
  init: RequestInit = {},
  authenticated = true,
): Promise<Response> {
  const execute = (token: string | null) => {
    const headers = new Headers(init.headers);
    if (authenticated && token) headers.set("Authorization", `Bearer ${token}`);
    if (init.body && !(init.body instanceof FormData))
      headers.set("Content-Type", "application/json");
    return fetch(`${API_BASE}${path}`, { ...init, headers });
  };
  const { accessToken: token, user } = useAuth.getState();
  let response = await execute(token);
  if (!response.ok) {
    const error = await responseError(response);
    if (
      !authenticated ||
      error.status !== 401 ||
      error.code !== "TOKEN_EXPIRED"
    ) {
      if (
        authenticated &&
        error.status === 401 &&
        useAuth.getState().accessToken === token
      )
        useAuth.getState().clear();
      throw error;
    }
    init.signal?.throwIfAborted();
    if (useAuth.getState().user?.id !== user?.id) throw error;
    await refreshAccessToken(token);
    init.signal?.throwIfAborted();
    const current = useAuth.getState();
    if (!current.accessToken || current.user?.id !== user?.id) throw error;
    response = await execute(current.accessToken);
    if (!response.ok) {
      const retryError = await responseError(response);
      if (response.status === 401 && useAuth.getState().accessToken === current.accessToken)
        useAuth.getState().clear();
      throw retryError;
    }
  }
  return response;
}
export async function api<T>(
  path: string,
  init: RequestInit = {},
  authenticated = true,
): Promise<T> {
  const response = await request(path, init, authenticated);
  return response.status === 204 ? (undefined as T) : response.json();
}
export function query(values: object): string {
  const params = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "")
      params.set(key, String(value));
  });
  return params.size ? `?${params}` : "";
}
export const json = (method: string, body?: unknown): RequestInit => ({
  method,
  ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
});
export async function downloadFile(path: string, fallback: string) {
  const response = await request(path);
  const disposition = response.headers.get("Content-Disposition") || "";
  const name = disposition.match(/filename="([^"]+)"/)?.[1] || fallback;
  const url = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name.replace(/[/\\]/g, "_");
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, refreshAccessToken } from "../client";
import { useAuth } from "../../store/auth";
import { tokens } from "../../test/fixtures";
const expired = () =>
  Response.json(
    {
      error: { code: "TOKEN_EXPIRED", message: "expired", request_id: "req-1" },
    },
    { status: 401 },
  );
const next = {
  ...tokens,
  access_token: "new-access",
  refresh_token: "new-refresh",
};
beforeEach(() => useAuth.getState().setTokens(tokens));
afterEach(() => {
  vi.unstubAllGlobals();
  useAuth.getState().clear();
});
describe("single flight token rotation", () => {
  it("rotates once for two expired requests and replays both with the new token", async () => {
    let refreshes = 0;
    const retried: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        if (url.endsWith("/auth/refresh")) {
          refreshes++;
          await new Promise((resolve) => setTimeout(resolve, 10));
          expect(JSON.parse(init.body as string)).toEqual({
            refresh_token: "old-refresh",
          });
          return Response.json(next);
        }
        const auth = new Headers(init.headers).get("Authorization");
        if (auth === "Bearer old-access") return expired();
        retried.push(auth!);
        return Response.json({ ok: true });
      }),
    );
    expect(await Promise.all([api("/sessions"), api("/manuals")])).toEqual([
      { ok: true },
      { ok: true },
    ]);
    expect(refreshes).toBe(1);
    expect(retried).toEqual(["Bearer new-access", "Bearer new-access"]);
    expect(useAuth.getState().refreshToken).toBe("new-refresh");
  });
  it("does not rotate again for an old 401 received after the first refresh settles", async () => {
    let refreshes = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        if (url.endsWith("/auth/refresh")) {
          refreshes++;
          return Response.json(next);
        }
        if (
          new Headers(init.headers).get("Authorization") === "Bearer old-access"
        ) {
          if (url.endsWith("/slow"))
            await new Promise((r) => setTimeout(r, 30));
          return expired();
        }
        return Response.json({ ok: true });
      }),
    );
    await Promise.all([api("/fast"), api("/slow")]);
    expect(refreshes).toBe(1);
  });
  it("clears credentials on refresh failure, preserving structured errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) =>
        url.endsWith("/auth/refresh")
          ? Response.json(
              {
                error: {
                  code: "UNAUTHORIZED",
                  message: "请重新登录",
                  request_id: "req-refresh",
                },
              },
              { status: 401 },
            )
          : expired(),
      ),
    );
    await expect(api("/sessions")).rejects.toMatchObject({
      code: "UNAUTHORIZED",
      request_id: "req-refresh",
    });
    expect(useAuth.getState().accessToken).toBeNull();
    expect(useAuth.getState().user).toBeNull();
  });
  it("does not resurrect a logged-out user when refresh completes", async () => {
    let resolve!: (response: Response) => void;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((r) => {
            resolve = r;
          }),
      ),
    );
    const flight = refreshAccessToken("old-access");
    useAuth.getState().clear();
    resolve(Response.json(next));
    await flight;
    expect(useAuth.getState().accessToken).toBeNull();
  });
  it("does not refresh other errors and handles 204", async () => {
    const fetcher = vi.fn(async () =>
      Response.json(
        {
          error: {
            code: "FORBIDDEN",
            message: "没有权限",
            request_id: "request-2",
          },
        },
        { status: 403 },
      ),
    );
    vi.stubGlobal("fetch", fetcher);
    await expect(api("/admin/users")).rejects.toBeInstanceOf(ApiError);
    expect(fetcher).toHaveBeenCalledTimes(1);
    fetcher.mockImplementation(async () => new Response(null, { status: 204 }));
    expect(await api("/logout")).toBeUndefined();
  });
});

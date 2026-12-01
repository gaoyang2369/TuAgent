import { expect, it, vi } from "vitest";
import { api } from "../client";
import { sessionTraces, tracesApi } from "../traces";
vi.mock("../client", async (original) => ({ ...await original<typeof import("../client")>(), api: vi.fn().mockResolvedValue({ items: [], total: 0 }) }));
it("encodes the session filter and requested page in one API request", async () => {
  await sessionTraces("session/a?b", 3);
  expect(api).toHaveBeenCalledExactlyOnceWith("/traces?page=3&page_size=100&session_id=session%2Fa%3Fb");
});
it("retains the unfiltered list contract for explicit callers", async () => {
  await tracesApi.list();
  expect(api).toHaveBeenCalledExactlyOnceWith("/traces?page=1&page_size=100");
});

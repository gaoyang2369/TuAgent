import { afterEach, describe, expect, it, vi } from "vitest";
import { resolveManual, resolveManuals, manualsApi } from "../manuals";
import { sessionTraces, tracesApi } from "../traces";
import type { Manual, Trace } from "../types";
afterEach(() => vi.restoreAllMocks());
describe("cross-page resource resolution", () => {
  it("collects ready editions across pages and excludes nonready alternatives", async () => {
    const item = { id: "a", document_number: "DOC", edition: "2025", status: "ready" } as Manual;
    vi.spyOn(manualsApi, "list")
      .mockResolvedValueOnce({ items: [item, { ...item, id: "failed", status: "failed" }], page: 1, page_size: 2, total: 3 })
      .mockResolvedValueOnce({ items: [{ ...item, id: "b", edition: "2026" }], page: 2, page_size: 2, total: 3 });
    expect((await resolveManuals("DOC", "")).map((manual) => manual.id)).toEqual(["a", "b"]);
  });
  it("requires exact document number and edition and continues beyond the first page", async () => {
    const matching = {
      id: "right",
      document_number: "A5E03379753",
      edition: "04/2018",
    } as Manual;
    const lookup = vi
      .spyOn(manualsApi, "list")
      .mockResolvedValueOnce({
        items: [{ ...matching, id: "wrong", edition: "01/2020" }],
        page: 1,
        page_size: 100,
        total: 101,
      })
      .mockResolvedValueOnce({
        items: [matching],
        page: 2,
        page_size: 100,
        total: 101,
      });
    expect(await resolveManual("A5E03379753", "04/2018")).toEqual(matching);
    expect(lookup).toHaveBeenLastCalledWith({
      q: "A5E03379753",
      page: 2,
      page_size: 100,
    });
  });
  it("returns null for a local baseline without an online original", async () => {
    vi.spyOn(manualsApi, "list").mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 100,
    });
    expect(await resolveManual("BASELINE", "2018")).toBeNull();
  });
  it("loads only the requested server-filtered session page without scanning global history", async () => {
    const result = { items: [{ run_id: "old", session_id: "wanted" } as Trace], page: 2,
      page_size: 100, total: 201, usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 } };
    const lookup = vi.spyOn(tracesApi, "list").mockResolvedValue(result);
    expect(await sessionTraces("wanted", 2)).toEqual(result);
    expect(lookup).toHaveBeenCalledExactlyOnceWith(2, "wanted");
  });
});

it("resolves an editionless citation only when the visible original is unambiguous", async () => {
  const manual = { id: "m1", document_number: "DOC", edition: "2026" } as Manual;
  const list = vi.spyOn(manualsApi, "list").mockResolvedValue({ items: [manual], page: 1, page_size: 100, total: 1 });
  expect(await resolveManual("DOC", "")).toEqual(manual);
  list.mockResolvedValue({ items: [manual, { ...manual, id: "m2", edition: "2025" }], page: 1, page_size: 100, total: 2 });
  await expect(resolveManual("DOC", "")).rejects.toThrow("多个可见版次");
  expect(await resolveManual("DOC", "2026")).toEqual(manual);
});

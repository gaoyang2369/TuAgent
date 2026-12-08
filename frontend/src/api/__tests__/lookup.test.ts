import { afterEach, expect, it, vi } from "vitest";
import { manualsApi, resolveManuals } from "../manuals";
import type { ResolvedManual } from "../types";

afterEach(() => vi.restoreAllMocks());
const item: ResolvedManual = {
  id: "m1", source: "manual", matched_by: "sha256", file_path: "/manuals/m1/file",
  edition: "2026", document_number: "g120", canonical_document_number: "DOC", canonical_edition: "2025",
  language: "en", status: "ready", scope: "private", file_name: "manual.pdf",
};
it("passes the citation to the resolver and keeps a fingerprint match with different registered metadata", async () => {
  const resolve = vi.spyOn(manualsApi, "resolve").mockResolvedValue({ items: [item, { ...item, status: "failed" }] });
  expect(await resolveManuals("DOC", "2025")).toEqual([item]);
  expect(resolve).toHaveBeenCalledWith("DOC", "2025");
});
it("keeps nonready results when no ready original is available and handles missing originals", async () => {
  const failed = { ...item, status: "failed" as const };
  const resolve = vi.spyOn(manualsApi, "resolve").mockResolvedValueOnce({ items: [failed] }).mockResolvedValue({ items: [] });
  expect(await resolveManuals("DOC", "")).toEqual([failed]);
  expect(await resolveManuals("OTHER", "")).toEqual([]);
  expect(resolve).toHaveBeenLastCalledWith("OTHER", "");
});

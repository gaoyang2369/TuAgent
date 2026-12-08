import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import CitationPreview from "../CitationPreview";
import SessionContext from "../SessionContext";
import DiagnosisEvidencePanel from "../DiagnosisEvidencePanel";
import { diagnosis } from "../../test/fixtures";
import { manualsApi } from "../../api/manuals";
import type { ResolvedManual, Session, Source } from "../../api/types";

vi.mock("../PdfViewerPanel", () => ({ default: ({ manualId, initialPage, filePath }: { manualId: string; initialPage: number; filePath: string }) =>
  <div data-testid="pdf" data-path={filePath}>{manualId}:{initialPage}</div> }));
const manual = { id: "old", document_number: "DOC", edition: "2025", language: "zh", file_name: "old.pdf", status: "failed" } as ResolvedManual;
it("shows registered device names in archived evidence without the internal profile version", () => {
  const { container } = render(<DiagnosisEvidencePanel diagnosis={diagnosis} onCitation={vi.fn()}
    sources={[{ table_name: diagnosis.table_name, display_name: "压缩机组" } as Source]} />);
  expect(container).toHaveTextContent("压缩机组");
  expect(container).not.toHaveTextContent("g120_sim_v1");
});
it("prefers the unique ready manual across editions", async () => {
  vi.spyOn(manualsApi, "resolve").mockResolvedValue({ items: [manual, { ...manual, id: "ready", edition: "2026", status: "ready" }] });
  render(<CitationPreview target={{ document_number: "DOC", edition: "", pdf_page: 7 }} />);
  expect(await screen.findByTestId("pdf")).toHaveTextContent("ready:7");
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
});
it("switches between ready editions while retaining the requested page", async () => {
  vi.spyOn(manualsApi, "resolve").mockResolvedValue({ items: [{ ...manual, status: "ready" }, { ...manual, id: "new", edition: "2026", status: "ready" }] });
  render(<CitationPreview target={{ document_number: "DOC", edition: "", pdf_page: 7 }} />);
  expect(await screen.findByTestId("pdf")).toHaveTextContent("old:7");
  fireEvent.click(screen.getByRole("combobox", { name: "选择手册版次" }));
  fireEvent.click(screen.getByRole("option", { name: /2026/ }));
  expect(screen.getByTestId("pdf")).toHaveTextContent("new:7");
});
it("closes the device menu when disabled and does not reopen after settlement", () => {
  const props = { session: { default_source: null } as Session, sources: [], onChange: vi.fn() };
  const { rerender } = render(<SessionContext {...props} disabled={false} />);
  fireEvent.click(screen.getByRole("button", { name: "目标设备" }));
  expect(screen.getByRole("button", { name: "由问题自动识别" })).toBeVisible();
  rerender(<SessionContext {...props} disabled />);
  rerender(<SessionContext {...props} disabled={false} />);
  expect(screen.queryByRole("button", { name: "由问题自动识别" })).not.toBeInTheDocument();
});

it.each(["baseline", "sha256"] as const)("shows the canonical edition and opens the resolved %s file", async (matched_by) => {
  const path = matched_by === "baseline" ? "/manuals/baseline/" + "a".repeat(64) + "/file" : "/manuals/old/file";
  vi.spyOn(manualsApi, "resolve").mockResolvedValue({ items: [{ ...manual, matched_by,
    canonical_edition: "02/2023", file_path: path }] });
  render(<CitationPreview target={{ document_number: "A5E33839529", edition: "", pdf_page: 905 }} />);
  expect(await screen.findByTestId("pdf")).toHaveAttribute("data-path", path);
  expect(screen.getByText(/版次 02\/2023 · 第 905 页/)).toBeVisible();
  expect(screen.getByText(matched_by === "baseline" ? "内置基线原件" : "文件指纹匹配")).toBeVisible();
  if (matched_by === "sha256") expect(screen.getByText(/对应知识库原件：old.pdf/)).toBeVisible();
});

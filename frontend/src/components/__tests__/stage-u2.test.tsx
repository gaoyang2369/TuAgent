import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { Tooltip } from "../primitives";
import { manualsApi } from "../../api/manuals";
import type { Manual, ManualInspectResult } from "../../api/types";
import { tokens } from "../../test/fixtures";
import { useAuth } from "../../store/auth";
import LoginPage from "../../pages/LoginPage";
import ManualsPage from "../../pages/ManualsPage";
import WorkspacePage from "../../pages/WorkspacePage";
import { sessionsApi } from "../../api/sessions";
import { telemetryApi } from "../../api/telemetry";

vi.mock("../PdfViewerPanel", () => ({ default: () => null }));
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); useAuth.getState().clear(); });

it("delays the accessible tooltip, preserves trigger events and dismisses pending or visible hints", () => {
  vi.useFakeTimers();
  const click = vi.fn();
  render(<dialog open><Tooltip content="快捷命令" shortcut="Ctrl+K">
    <button title="原生" aria-label="命令" onClick={click}>打开</button></Tooltip></dialog>);
  const button = screen.getByRole("button", { name: "命令" });
  expect(button).not.toHaveAttribute("title");
  fireEvent.pointerEnter(button);
  act(() => vi.advanceTimersByTime(139));
  expect(screen.queryByRole("tooltip")).toBeNull();
  act(() => vi.advanceTimersByTime(1));
  const tip = within(screen.getByRole("dialog")).getByRole("tooltip");
  expect(tip).toHaveTextContent("Ctrl+K");
  expect(button).toHaveAttribute("aria-describedby", tip.id);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("tooltip")).toBeNull();
  fireEvent.pointerEnter(button);
  fireEvent.pointerDown(button);
  fireEvent.click(button);
  act(() => vi.advanceTimersByTime(150));
  expect(screen.queryByRole("tooltip")).toBeNull();
  expect(click).toHaveBeenCalledOnce();
});
it("shows keyboard focus hints and ignores touch hover", () => {
  vi.useFakeTimers();
  render(<Tooltip content="保存"><button>应用</button></Tooltip>);
  const button = screen.getByRole("button");
  const touch = new Event("pointerover", { bubbles: true });
  Object.defineProperty(touch, "pointerType", { value: "touch" });
  fireEvent(button, touch);
  act(() => vi.advanceTimersByTime(140));
  expect(screen.queryByRole("tooltip")).toBeNull();
  act(() => button.focus());
  act(() => vi.advanceTimersByTime(140));
  expect(screen.getByRole("tooltip")).toHaveTextContent("保存");
  act(() => button.blur());
  expect(button).not.toHaveAttribute("aria-describedby");
});
it("shows the SZTU crest and laboratory on login and in the engineer draft", async () => {
  useAuth.getState().clear();
  const login = render(<MemoryRouter><LoginPage /></MemoryRouter>);
  expect(screen.getByAltText("深圳技术大学")).toHaveAttribute("src", expect.stringContaining("sztu-logo"));
  expect(screen.getByText("SZTU · MSPIC LAB")).toBeVisible();
  login.unmount();
  useAuth.getState().setTokens(tokens);
  vi.spyOn(sessionsApi, "list").mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
  vi.spyOn(telemetryApi, "sources").mockResolvedValue({ items: [] });
  await act(async () => { render(<MemoryRouter><WorkspacePage /></MemoryRouter>); });
  expect(screen.getByRole("heading", { name: "新对话" }).parentElement).toHaveTextContent("MSPIC");
  expect(screen.getByRole("heading", { name: "从设备现象开始诊断" })).toBeVisible();
  expect(screen.getByAltText("深圳技术大学")).toBeVisible();
  expect(screen.getByText("SZTU · MSPIC LAB")).toBeVisible();
});
it("prefills selected and dropped PDFs, preserves edits, ignores late responses and allows manual fallback", async () => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
  useAuth.getState().setTokens(tokens);
  vi.spyOn(manualsApi, "list").mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 });
  const result: ManualInspectResult = { sha256: "a".repeat(64), page_count: 2, duplicate_scopes: [], matches_baseline: true,
    detected: { document_number: "A5E33839529", edition: "02/2023", language: "en-US",
      device_series: "G120", control_units: ["CU240B-2", "CU240E-2"], firmware_versions: ["4.7 SP14"] } };
  let resolveFirst!: (value: ManualInspectResult) => void;
  const inspect = vi.spyOn(manualsApi, "inspect").mockImplementationOnce(() => new Promise((done) => { resolveFirst = done; }))
    .mockResolvedValueOnce(result).mockRejectedValueOnce(new Error("offline"));
  render(<ManualsPage />);
  fireEvent.click(screen.getByRole("button", { name: "上传 PDF 手册" }));
  const modal = within(screen.getByRole("dialog"));
  const input = modal.getByLabelText("选择 PDF 文件");
  const file = (name: string) => new File(["%PDF-"], name, { type: "application/pdf" });
  fireEvent.change(input, { target: { files: [file("first.pdf")] } });
  expect(modal.getByRole("status")).toHaveTextContent("正在识别");
  fireEvent.change(modal.getByLabelText("语言"), { target: { value: "de" } });
  fireEvent.drop(input.parentElement!, { dataTransfer: { files: [file("second.pdf")] } });
  expect(await modal.findByText(/内置 G120 基线手册同源/)).toBeVisible();
  expect(inspect.mock.calls[0][1]?.aborted).toBe(true);
  await act(async () => resolveFirst({ ...result, detected: { ...result.detected, document_number: "OLD" } }));
  for (const [label, value] of Object.entries({ 文档编号: "A5E33839529", 版次: "02/2023", 设备系列: "G120",
    控制单元: "CU240B-2, CU240E-2", 固件版本: "4.7 SP14", 语言: "de" })) expect(modal.getByLabelText(label)).toHaveValue(value);
  await act(async () => { fireEvent.change(input, { target: { files: [file("third.pdf")] } }); });
  expect(modal.queryByRole("alert")).toBeNull();
  expect(modal.getByLabelText("文档编号")).toHaveValue("");
  fireEvent.change(modal.getByLabelText("文档编号"), { target: { value: "MANUAL" } });
  expect(modal.getByLabelText("文档编号")).toHaveValue("MANUAL");
  expect(modal.getByRole("button", { name: "上传并构建索引" })).toBeEnabled();
});

it("distinguishes published indexes from the latest job and runtime fallback", async () => {
  useAuth.getState().setTokens(tokens);
  const manual: Manual = {
    id: "1", owner_id: tokens.user.id, scope: "private", file_name: "rules.pdf",
    file_size_bytes: 1000, sha256: "a".repeat(64), document_number: "Doc", edition: "1",
    device_series: "G120", language: "en", control_units: [], firmware_versions: [],
    page_start: null, page_end: null, status: "ready", indexed_entries_count: 10,
    has_vectors: false, error_message: null, created_at: "", latest_job: null,
  };
  vi.spyOn(manualsApi, "list").mockResolvedValue({ items: [
    manual,
    { ...manual, id: "2", file_name: "vectors.pdf", has_vectors: true },
    { ...manual, id: "3", file_name: "retry.pdf", has_vectors: true, status: "failed", error_message: "构建超时" },
    { ...manual, id: "4", file_name: "new.pdf", indexed_entries_count: 0, status: "failed" },
  ], total: 4, page: 1, page_size: 20 });
  render(<ManualsPage />);
  expect(await screen.findByText("仅规则索引")).toBeVisible();
  expect(screen.getAllByText("含向量索引")).toHaveLength(2);
  const failed = screen.getByRole("row", { name: /retry.pdf/ });
  expect(failed).toHaveTextContent("含向量索引");
  expect(failed).toHaveTextContent("构建失败");
  expect(screen.getByText("尚未建成索引")).toBeVisible();
  expect(screen.getByText(/查询可回退到规则检索/)).toBeVisible();
  expect(screen.queryByText("向量检索已启用")).toBeNull();
  act(() => useAuth.getState().clear());
  expect(screen.queryByText("retry.pdf")).toBeNull();
});

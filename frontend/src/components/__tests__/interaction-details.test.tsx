import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { useSearch, useSearchFilter } from "../../lib/useSearch";
import ConfirmModal from "../ConfirmModal";
import ErrorBoundary from "../ErrorBoundary";
import { EvidenceReference } from "../primitives";
import WorkspacePage from "../../pages/WorkspacePage";
import ManualsPage from "../../pages/ManualsPage";
import ReportsPage from "../../pages/ReportsPage";
import AdminPage from "../../pages/AdminPage";
import { sessionsApi } from "../../api/sessions";
import { telemetryApi } from "../../api/telemetry";
import { manualsApi } from "../../api/manuals";
import { diagnosesApi } from "../../api/diagnoses";
import { adminApi } from "../../api/admin";
import { useAuth } from "../../store/auth";
import { tokens, quotaDefaults } from "../../test/fixtures";
vi.mock("../Chart", () => ({ default: () => null }));
vi.mock("../PdfViewerPanel", () => ({ default: () => null }));
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });
it.each([
  [WorkspacePage, "搜索会话", "sessions"], [ManualsPage, "搜索手册", "manuals"],
  [ReportsPage, "搜索报告", "reports"], [AdminPage, "搜索用户", "users"],
] as const)("debounces the %s page search for exactly 250ms", async (Page, label, target) => {
  vi.useFakeTimers(); useAuth.getState().setTokens(tokens);
  const empty = { items: [], page: 1, page_size: 20, total: 0 };
  const spies = { sessions: vi.spyOn(sessionsApi, "list").mockResolvedValue(empty),
    manuals: vi.spyOn(manualsApi, "list").mockResolvedValue(empty), reports: vi.spyOn(diagnosesApi, "list").mockResolvedValue(empty),
    users: vi.spyOn(adminApi, "users").mockResolvedValue({ ...empty, quota_defaults: quotaDefaults }) };
  vi.spyOn(adminApi, "usageSummary").mockResolvedValue({ day: "2026-12-08", items: [] });
  vi.spyOn(telemetryApi, "sources").mockResolvedValue({ items: [] });
  vi.spyOn(adminApi, "overview").mockResolvedValue({ user_count: 1, session_count: 0, diagnosis_count: 0, manual_count: 0,
    last_7_days: { daily: [], run_count: 0, total_tokens: 0 } });
  await act(async () => { render(<MemoryRouter><Page /></MemoryRouter>); });
  const input = screen.getByRole("textbox", { name: label });
  fireEvent.change(input, { target: { value: "电" } });
  await act(async () => { vi.advanceTimersByTime(200); });
  fireEvent.change(input, { target: { value: "电机" } });
  expect(input).toHaveValue("电机");
  await act(async () => { vi.advanceTimersByTime(249); });
  expect(spies[target]).toHaveBeenCalledTimes(1);
  await act(async () => { vi.advanceTimersByTime(1); });
  expect(spies[target]).toHaveBeenCalledTimes(2);
  if (target === "sessions" || target === "users") expect(spies[target]).toHaveBeenLastCalledWith("电机", 1);
  else expect(spies[target]).toHaveBeenLastCalledWith(expect.objectContaining({ q: "电机", page: 1 }));
});
it("commits search and page reset together and clears the timer on unmount", () => {
  vi.useFakeTimers();
  const { result, unmount } = renderHook(() => useSearch());
  act(() => result.current.setPage(3));
  act(() => result.current.setQ("新查询"));
  expect(result.current.page).toBe(3);
  act(() => vi.advanceTimersByTime(250));
  expect(result.current).toMatchObject({ query: "新查询", page: 1 });
  act(() => result.current.setQ("清理"));
  unmount(); expect(vi.getTimerCount()).toBe(0);
});
it.each([[ReportsPage, "主故障码", "primary_code"], [ManualsPage, "设备系列筛选", "device_series"]] as const)(
  "debounces the secondary filter %s", async (Page, label, field) => {
    vi.useFakeTimers(); useAuth.getState().setTokens(tokens);
    const empty = { items: [], total: 0, page: 1, page_size: 20 };
    const reports = vi.spyOn(diagnosesApi, "list").mockResolvedValue(empty);
    const manuals = vi.spyOn(manualsApi, "list").mockResolvedValue(empty);
    vi.spyOn(telemetryApi, "sources").mockResolvedValue({ items: [] });
    await act(async () => { render(<MemoryRouter><Page /></MemoryRouter>); });
    const lookup = field === "primary_code" ? reports : manuals;
    fireEvent.change(screen.getByRole("textbox", { name: label }), { target: { value: "G120" } });
    await act(async () => vi.advanceTimersByTime(249));
    expect(lookup).toHaveBeenCalledOnce();
    await act(async () => vi.advanceTimersByTime(1));
    expect(lookup).toHaveBeenCalledTimes(2);
    expect(lookup).toHaveBeenLastCalledWith(expect.objectContaining({ [field]: "G120", page: 1 }));
  });
it("resets committed and pending filters together without a delayed duplicate request", () => {
  vi.useFakeTimers();
  const { result } = renderHook(() => {
    const search = useSearch();
    return { search, filter: useSearchFilter(search.setPage) };
  });
  act(() => { result.current.search.setQ("old"); result.current.filter.setValue("G120"); });
  act(() => vi.advanceTimersByTime(250));
  act(() => { result.current.search.setQ("pending"); result.current.filter.setValue("pending"); });
  act(() => { result.current.search.reset(); result.current.filter.reset(); });
  expect(vi.getTimerCount()).toBe(0);
  act(() => vi.advanceTimersByTime(500));
  expect(result.current.search).toMatchObject({ q: "", query: "", page: 1 });
  expect(result.current.filter).toMatchObject({ value: "", query: "" });
});
it("confirmation cancels with Escape without executing and prevents duplicate submissions", async () => {
  let finish!: () => void;
  const action = vi.fn(() => new Promise<void>((resolve) => { finish = resolve; })), onClose = vi.fn();
  render(<ConfirmModal title="删除报告" message="此操作不可撤销。" action={action} onClose={onClose} />);
  fireEvent(screen.getByRole("dialog"), new Event("cancel", { bubbles: true, cancelable: true }));
  expect(onClose).toHaveBeenCalledOnce(); expect(action).not.toHaveBeenCalled();
  onClose.mockClear();
  fireEvent.click(screen.getByRole("button", { name: "确认" }));
  fireEvent.click(screen.getByRole("button", { name: "正在处理…" }));
  fireEvent(screen.getByRole("dialog"), new Event("cancel", { bubbles: true, cancelable: true }));
  expect(action).toHaveBeenCalledOnce(); expect(onClose).not.toHaveBeenCalled();
  await act(async () => finish());
  expect(onClose).toHaveBeenCalledOnce();
});
it("keeps failed confirmation open and allows retry", async () => {
  const onClose = vi.fn(), action = vi.fn().mockRejectedValueOnce(new Error("删除失败")).mockResolvedValueOnce(undefined);
  render(<ConfirmModal title="删除报告" message="确认删除？" action={action} onClose={onClose} />);
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "确认" })));
  expect(screen.getByRole("alert")).toHaveTextContent("删除失败"); expect(onClose).not.toHaveBeenCalled();
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "确认" })));
  expect(onClose).toHaveBeenCalledOnce();
});
it("shows visible evidence copy feedback for 1.5 seconds and preserves the exact reference", async () => {
  vi.useFakeTimers(); const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  const value = "sim_normal/g120_sim_v1/window/123";
  render(<EvidenceReference value={value} />);
  await act(async () => fireEvent.click(screen.getByRole("button")));
  expect(writeText).toHaveBeenCalledWith(value);
  expect(screen.getByRole("status")).toHaveTextContent("已复制");
  expect(screen.getByRole("status")).not.toHaveClass("sr-only");
  act(() => vi.advanceTimersByTime(1500)); expect(screen.getByRole("status")).toBeEmptyDOMElement();
});
it("renders a recoverable global fallback without exposing the exception", () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  function Broken(): never { throw new Error("internal-sensitive-error"); }
  render(<ErrorBoundary><Broken /></ErrorBoundary>);
  expect(screen.getByRole("alert")).toHaveTextContent("页面暂时无法显示");
  expect(screen.getByRole("link", { name: "返回工作台" })).toHaveAttribute("href", "/workspace");
  expect(document.body).not.toHaveTextContent("internal-sensitive-error");
});

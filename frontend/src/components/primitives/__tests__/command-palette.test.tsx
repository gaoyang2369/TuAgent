import { useState } from "react";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, beforeAll, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { CommandPalette, type CommandItem } from "../CommandPalette";
import AppLayout from "../../AppLayout";
import { sessionsApi } from "../../../api/sessions";
import { authApi } from "../../../api/auth";
import { useAuth } from "../../../store/auth";
import { tokens } from "../../../test/fixtures";
import type { Session } from "../../../api/types";

vi.mock("../../../api/sessions", () => ({ sessionsApi: { list: vi.fn(), create: vi.fn() } }));
vi.mock("../../../api/auth", () => ({ authApi: { me: vi.fn() } }));
// jsdom has no native dialog methods; browser behavior is covered by Playwright.
beforeAll(() => {
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value: function (this: HTMLDialogElement) { this.open = true; } },
    close: { configurable: true, value: function (this: HTMLDialogElement) { this.open = false; } },
  });
});
afterAll(() => {
  Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
  Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
});
beforeEach(() => {
  vi.mocked(sessionsApi.list).mockResolvedValue({ items: [{ id: "recent-1", title: "最近过压排查" } as Session], page: 1, page_size: 20, total: 1 });
  vi.mocked(authApi.me).mockResolvedValue({ ...tokens.user, stats: { session_count: 1, diagnosis_record_count: 0, private_manual_count: 0 } });
  useAuth.setState({ user: tokens.user });
});
function Harness({ items }: { items: CommandItem[] }) {
  const [open, setOpen] = useState(false);
  return <CommandPalette open={open} onOpenChange={setOpen} items={items} />;
}
function locationView() {
  function Location() { const location = useLocation(); return <p data-testid="location">{location.pathname}{location.search}</p>; }
  return render(<MemoryRouter initialEntries={["/workspace"]}><Routes><Route element={<AppLayout />}><Route path="*" element={<Location />} /></Route></Routes></MemoryRouter>);
}
it.each(["ctrlKey", "metaKey"])("opens via %s+K, filters and executes with the keyboard", async (modifier) => {
  const first = vi.fn(), second = vi.fn();
  render(<Harness items={[{ id: "a", label: "诊断工作台", onSelect: first }, { id: "b", label: "PDF 知识库", onSelect: second }]} />);
  fireEvent.keyDown(document, { key: "k", [modifier]: true });
  const input = screen.getByRole("combobox", { name: "搜索命令或会话" });
  expect(input).toHaveFocus();
  fireEvent.keyDown(input, { key: "ArrowUp" });
  expect(screen.getByRole("option", { name: "PDF 知识库" })).toHaveAttribute("aria-selected", "true");
  fireEvent.keyDown(input, { key: "ArrowDown" });
  expect(screen.getByRole("option", { name: "诊断工作台" })).toHaveAttribute("aria-selected", "true");
  fireEvent.change(input, { target: { value: "pdf 知识" } });
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(second).toHaveBeenCalledOnce();
  expect(first).not.toHaveBeenCalled();
});
it("handles empty results, Escape cancellation and backdrop dismissal", () => {
  render(<><button>原焦点</button><Harness items={[]} /></>);
  screen.getByRole("button", { name: "原焦点" }).focus();
  fireEvent.keyDown(document, { key: "k", ctrlKey: true });
  expect(screen.getByText("没有匹配的命令或会话")).toBeInTheDocument();
  fireEvent.keyDown(screen.getByRole("combobox"), { key: "Enter" });
  fireEvent(screen.getByRole("dialog"), new Event("cancel", { cancelable: true }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "原焦点" })).toHaveFocus();
  fireEvent.keyDown(document, { key: "k", ctrlKey: true });
  fireEvent.click(screen.getByRole("dialog"), { clientX: -1, clientY: -1 });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
it("does not interrupt another modal or IME composition", () => {
  render(<><dialog open aria-label="上传手册" /><Harness items={[]} /></>);
  fireEvent.keyDown(document, { key: "k", ctrlKey: true });
  expect(screen.queryByRole("dialog", { name: "快捷命令" })).not.toBeInTheDocument();
  screen.getByRole("dialog").removeAttribute("open");
  fireEvent.keyDown(document, { key: "k", ctrlKey: true, isComposing: true });
  expect(screen.queryByRole("dialog", { name: "快捷命令" })).not.toBeInTheDocument();
});
it("prevents duplicate submissions and reports a failed action without closing", async () => {
  let reject!: (error: Error) => void;
  const run = vi.fn(() => new Promise<void>((_, fail) => { reject = fail; }));
  render(<Harness items={[{ id: "create", label: "新建诊断会话", onSelect: run }]} />);
  fireEvent.keyDown(document, { key: "k", ctrlKey: true });
  fireEvent.click(screen.getByRole("option"));
  fireEvent.click(screen.getByRole("option"));
  expect(run).toHaveBeenCalledOnce();
  await act(async () => reject(new Error("创建失败")));
  expect(screen.getByRole("alert")).toHaveTextContent("创建失败");
  expect(screen.getByRole("dialog")).toBeInTheDocument();
});
it("loads recent sessions only when opened, navigates and creates via the existing API", async () => {
  locationView();
  await screen.findByRole("button", { name: "快捷命令" });
  expect(sessionsApi.list).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "快捷命令" }));
  fireEvent.click(await screen.findByRole("option", { name: /最近过压排查/ }));
  await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/workspace?session=recent-1"));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(sessionsApi.list).toHaveBeenCalledWith("", 1);
  fireEvent.keyDown(document, { key: "k", ctrlKey: true });
  expect(within(screen.getByRole("dialog")).queryByText("管理后台")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("option", { name: /PDF 知识库/ }));
  await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/manuals"));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  vi.mocked(sessionsApi.create).mockResolvedValue({ id: "new-session" } as Session);
  fireEvent.keyDown(document, { key: "k", metaKey: true });
  fireEvent.click(screen.getByRole("option", { name: /新建诊断会话/ }));
  await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/workspace?session=new-session"));
  expect(sessionsApi.create).toHaveBeenCalledExactlyOnceWith();
});
it("offers admin navigation and keeps commands usable if recent sessions fail", async () => {
  const admin = { ...tokens.user, role: "admin" as const };
  useAuth.setState({ user: admin });
  vi.mocked(authApi.me).mockResolvedValue({ ...admin, stats: { session_count: 0, diagnosis_record_count: 0, private_manual_count: 0 } });
  vi.mocked(sessionsApi.list).mockRejectedValue(new Error("offline"));
  locationView();
  fireEvent.keyDown(document, { key: "k", ctrlKey: true });
  expect(await screen.findByRole("alert")).toHaveTextContent("最近会话加载失败");
  fireEvent.click(screen.getByRole("option", { name: /管理后台/ }));
  await waitFor(() => expect(screen.getByTestId("location")).toHaveTextContent("/admin"));
});

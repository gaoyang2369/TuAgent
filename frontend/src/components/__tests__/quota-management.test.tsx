import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { adminApi } from "../../api/admin";
import { authApi } from "../../api/auth";
import { telemetryApi } from "../../api/telemetry";
import AdminPage from "../../pages/AdminPage";
import { useAuth } from "../../store/auth";
import { accessFor, defaultOverrides, quotaDefaults, quotaFixture, tokens } from "../../test/fixtures";
import AppLayout from "../AppLayout";
import { ErrorNotice } from "../ui";

vi.mock("../Chart", () => ({ default: () => null }));
const admin = { ...tokens.user, role: "admin" as const, ...accessFor("admin") };

beforeEach(() => {
  useAuth.getState().setUser(admin);
  HTMLDialogElement.prototype.showModal = function () { this.open = true; };
  HTMLDialogElement.prototype.close = function () { this.open = false; };
});
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

function mockAdmin() {
  vi.spyOn(adminApi, "overview").mockResolvedValue({ user_count: 1, session_count: 0, diagnosis_count: 0,
    manual_count: 0, last_7_days: { run_count: 0, total_tokens: 0, daily: [] } });
  let quota = quotaFixture({ ...defaultOverrides, daily_token_limit: 10 });
  const list = vi.spyOn(adminApi, "users").mockImplementation(async () => ({
    items: [{ ...admin, quota }], quota_defaults: quotaDefaults, total: 1, page: 1, page_size: 20,
  }));
  const usage = vi.spyOn(adminApi, "usageSummary").mockImplementation(async (day) => ({ day: day!, items: [] }));
  const patch = vi.fn(async (url: string, init: RequestInit) => {
    expect(url).toMatch(/\/admin\/users\/engineer-1\/quota$/);
    expect(init.method).toBe("PATCH");
    quota = quotaFixture(JSON.parse(String(init.body)));
    return Response.json(quota);
  });
  vi.stubGlobal("fetch", patch);
  return { list, usage, patch };
}

it("edits self quota, validates inputs, and refreshes both admin sections after each save", async () => {
  const { list, usage, patch } = mockAdmin();
  render(<AdminPage />);
  expect(await screen.findByText("已用尽")).toBeVisible();
  const edit = await screen.findByRole("button", { name: "为 engineer 配置配额" });
  fireEvent.click(edit);
  const form = within(screen.getByRole("dialog"));
  const save = form.getByText("保存配额");
  fireEvent.change(form.getByLabelText("自定义 Token 上限"), { target: { value: "1.5" } });
  fireEvent.click(save);
  expect(await form.findByRole("alert")).toHaveTextContent("正整数");
  fireEvent.click(form.getByText("200 万"));
  const concurrent = form.getByLabelText(/最大并发运行数/);
  fireEvent.change(concurrent, { target: { value: "256" } });
  fireEvent.click(save);
  expect(await form.findByRole("alert")).toHaveTextContent("255");
  fireEvent.change(concurrent, { target: { value: "4" } });
  const cost = form.getByLabelText(/每日费用上限/);
  fireEvent.change(cost, { target: { value: "-1" } });
  fireEvent.click(save);
  expect(await form.findByRole("alert")).toHaveTextContent("USD");
  expect(patch).not.toHaveBeenCalled();
  fireEvent.change(cost, { target: { value: "0.1234" } });
  patch.mockRejectedValueOnce(new Error("保存失败"));
  fireEvent.click(save);
  expect(await form.findByRole("alert")).toHaveTextContent("保存失败");
  expect(cost).toHaveValue("0.1234");
  fireEvent.click(save);
  expect(await screen.findByText("435,000 / 2,000,000")).toBeVisible();
  const sent = () => JSON.parse(String(patch.mock.calls.at(-1)![1].body));
  expect(sent()).toEqual({ daily_token_limit: 2000000, max_concurrent_runs: 4, daily_cost_limit_usd: "0.1234" });
  fireEvent.click(edit);
  fireEvent.click(screen.getByLabelText("不限额"));
  fireEvent.click(screen.getByText("保存配额"));
  expect(await screen.findByText("435,000 / 不限")).toBeVisible();
  expect(sent().daily_token_limit).toBe(0);
  fireEvent.click(edit);
  fireEvent.click(screen.getByText("恢复系统默认"));
  expect(await screen.findByText("435,000 / 500,000")).toBeVisible();
  expect(sent()).toEqual(defaultOverrides);
  expect(list).toHaveBeenCalledTimes(4);
  expect(usage).toHaveBeenCalledTimes(4);
});

it("uses the selected UTC date and replaces an empty day with a retriable error", async () => {
  const { usage } = mockAdmin();
  render(<AdminPage />);
  expect(await screen.findByText("所选 UTC 日期暂无运行记录")).toBeVisible();
  expect(usage).toHaveBeenCalledWith(new Date().toISOString().slice(0, 10));
  usage.mockRejectedValueOnce(new Error("汇总读取失败"));
  fireEvent.change(screen.getByLabelText("UTC 日期"), { target: { value: "2020-01-01" } });
  expect(await screen.findByRole("alert")).toHaveTextContent("汇总读取失败");
  expect(screen.queryByText("所选 UTC 日期暂无运行记录")).toBeNull();
  fireEvent.click(screen.getByText("重试读取用量"));
  expect(await screen.findByText("所选 UTC 日期暂无运行记录")).toBeVisible();
  expect(usage).toHaveBeenLastCalledWith("2020-01-01");
});

it("reads the signed-in account quota on each popover open", async () => {
  useAuth.getState().setUser(tokens.user);
  vi.spyOn(authApi, "me").mockResolvedValue({ ...tokens.user, stats: { session_count: 1, diagnosis_record_count: 2, private_manual_count: 0 } });
  vi.spyOn(telemetryApi, "overview").mockRejectedValue(new Error());
  const quota = vi.spyOn(authApi, "quota").mockResolvedValueOnce(quotaFixture())
    .mockResolvedValueOnce(quotaFixture({ ...defaultOverrides, daily_token_limit: 0 }))
    .mockResolvedValueOnce(quotaFixture({ ...defaultOverrides, daily_token_limit: 100 }));
  render(<MemoryRouter><AppLayout /></MemoryRouter>);
  const toggle = screen.getByRole("button", { name: "账户信息" });
  expect(quota).not.toHaveBeenCalled();
  for (const text of ["剩余 65,000 Token", "435,000 / 不限", "今日Token配额已用尽，UTC 次日重置或联系管理员提额。"]) {
    fireEvent.click(toggle);
    expect(await screen.findByText(text)).toBeVisible();
    fireEvent.click(toggle);
  }
  await waitFor(() => expect(quota).toHaveBeenCalledTimes(3));
});

it("keeps the error code and request ID with quota recovery guidance", () => {
  render(<ErrorNotice error={new ApiError(429, "QUOTA_EXCEEDED", "今日诊断配额已用尽", "quota-request")} />);
  const alert = screen.getByRole("alert");
  for (const text of ["UTC 次日 00:00", "管理后台调高配额", "QUOTA_EXCEEDED", "quota-request"])
    expect(alert).toHaveTextContent(text);
});

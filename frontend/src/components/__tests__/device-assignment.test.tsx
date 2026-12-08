import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import AdminPage from "../../pages/AdminPage";
import { adminApi } from "../../api/admin";
import { useAuth } from "../../store/auth";
import { accessFor, tokens, quotaDefaults, quotaFixture } from "../../test/fixtures";

vi.mock("../Chart", () => ({ default: () => null }));
afterEach(() => vi.restoreAllMocks());

it("retains selected devices on failure and refreshes the engineer row after retry", async () => {
  const engineer = { ...tokens.user, assigned_devices: ["sim_normal"], quota: quotaFixture() };
  const admin = { ...engineer, id: "admin", role: "admin" as const, ...accessFor("admin") };
  useAuth.getState().setUser(admin);
  vi.spyOn(adminApi, "overview").mockResolvedValue({ user_count: 2, session_count: 0,
    diagnosis_count: 0, manual_count: 0, last_7_days: { run_count: 0, total_tokens: 0, daily: [] } });
  vi.spyOn(adminApi, "usageSummary").mockResolvedValue({ day: engineer.quota.day, items: [] });
  const page = { quota_defaults: quotaDefaults, total: 1, page: 1, page_size: 20 };
  const list = vi.spyOn(adminApi, "users").mockResolvedValue({ ...page, items: [engineer] });
  const save = vi.spyOn(adminApi, "updateUserDevices").mockRejectedValueOnce(new Error("保存失败"))
    .mockImplementation(async (user_id, assigned_devices) => {
      list.mockResolvedValue({ ...page, items: [{ ...engineer, assigned_devices }] });
      return { user_id, assigned_devices };
    });
  Object.defineProperties(HTMLDialogElement.prototype, {
    showModal: { configurable: true, value: function (this: HTMLDialogElement) { this.open = true; } },
    close: { configurable: true, value: function (this: HTMLDialogElement) { this.open = false; } },
  });
  try {
    render(<AdminPage />);
    fireEvent.click(await screen.findByRole("button", { name: "为 engineer 分配设备" }));
    const dialog = within(screen.getByRole("dialog"));
    const third = dialog.getByRole("checkbox", { name: /DEV-03/ });
    fireEvent.click(third);
    fireEvent.click(dialog.getByRole("button", { name: "保存分配" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("保存失败");
    expect(third).toBeChecked();
    fireEvent.click(dialog.getByRole("button", { name: "保存分配" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("3# 变频电机")).toBeVisible();
    expect(save).toHaveBeenLastCalledWith(engineer.id, ["sim_normal", "sim_f30002_overvoltage"]);
  } finally {
    Reflect.deleteProperty(HTMLDialogElement.prototype, "showModal");
    Reflect.deleteProperty(HTMLDialogElement.prototype, "close");
  }
});

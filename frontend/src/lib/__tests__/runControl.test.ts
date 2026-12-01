import { expect, it, vi } from "vitest";
import { createRunControl } from "../runControl";
import { sessionsApi } from "../../api/sessions";
it("immediately aborts before a run id arrives and cancels a late id once", () => {
  const abort = vi.spyOn(sessionsApi, "abort").mockResolvedValue({});
  const control = createRunControl(vi.fn());
  control.cancel(); expect(control.controller.signal.aborted).toBe(true);
  expect(abort).not.toHaveBeenCalled();
  control.start("late-run"); control.cancel();
  expect(abort).toHaveBeenCalledExactlyOnceWith("late-run");
});
it("retries a failed backend cancellation on another stop request", async () => {
  const abort = vi.spyOn(sessionsApi, "abort").mockRejectedValueOnce(new Error("offline")).mockResolvedValue({});
  const error = vi.fn(), control = createRunControl(error);
  control.start("r"); control.cancel();
  await Promise.resolve();
  expect(error).toHaveBeenCalledOnce(); control.cancel();
  expect(abort).toHaveBeenCalledTimes(2);
});
it("never aborts an already ended run during cleanup", () => {
  const abort = vi.spyOn(sessionsApi, "abort").mockResolvedValue({});
  const control = createRunControl(vi.fn());
  control.start("r"); control.end(); control.cancel();
  expect(abort).not.toHaveBeenCalled();
});

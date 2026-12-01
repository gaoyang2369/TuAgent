import { afterEach, expect, it, vi } from "vitest";
import { telemetryApi } from "../telemetry";
afterEach(() => vi.restoreAllMocks());
it("sends overview bounds and cancellation, and preserves single-field event callers", async () => {
  const fetcher = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ items: [] })));
  const controller = new AbortController();
  await telemetryApi.overview(controller.signal, 300);
  expect(fetcher).toHaveBeenLastCalledWith(expect.stringContaining("/telemetry/overview?summary_window_seconds=300"), expect.objectContaining({ signal: controller.signal }));
  fetcher.mockResolvedValueOnce(new Response(JSON.stringify({ events: [{ code: "F07011" }] })));
  const result = await telemetryApi.events("sim_normal", { last_seconds: 900 });
  expect(fetcher).toHaveBeenLastCalledWith(expect.stringContaining("code_field=fault_code"), expect.anything());
  expect(result.events[0].code_field).toBe("fault_code");
});
it("uses all-mode and an exclusive absolute time window for the monitor", async () => {
  const fetcher = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ events: [{ code: "A07910", code_field: "alarm_code" }] })));
  const controller = new AbortController();
  const result = await telemetryApi.events("sim_normal", { start_ms: 1000, end_ms: 2000 }, "all", controller.signal);
  expect(fetcher).toHaveBeenCalledWith(expect.stringContaining("start_ms=1000&end_ms=2000&code_field=all"), expect.objectContaining({ signal: controller.signal }));
  expect(result.events[0].code_field).toBe("alarm_code");
});

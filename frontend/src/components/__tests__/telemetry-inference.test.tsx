import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { telemetryApi } from "../../api/telemetry";
import type { Session } from "../../api/types";
import { diagnosis } from "../../test/fixtures";
import TelemetryChartPanel from "../TelemetryChartPanel";
vi.mock("../Chart", () => ({ default: () => <div role="img" aria-label="测试波形" /> }));
vi.mock("../../api/telemetry", () => ({ telemetryApi: { metadata: vi.fn(), series: vi.fn(), health: vi.fn() } }));
const session = { default_source: null, default_window_mode: "none", default_last_seconds: null } as Session;
const inferred = { tableName: "sim_normal", window: { start_ms: 1000, end_ms: 2000 } };
beforeEach(() => {
  vi.mocked(telemetryApi.metadata).mockResolvedValue({ fields: ["dc_voltage", "speed_actual", "current_actual", "motor_temp", "torque_actual", "actual_power", "inverter_temp"].map((field_name) =>
    ({ field_name, description: field_name, canonical_unit: "V", scale_factor: 1, offset_value: 0 })) });
  vi.mocked(telemetryApi.series).mockResolvedValue({ table_name: "sim_normal", profile_version: "v1",
    requested_range: { start_ms: 1000, end_ms: 2000 }, fields: [], points: [{ id: 1, timestamp_ms: 1000, time_beijing: "" }],
    downsampled: false, fault_markers: [], markers_truncated: false });
  vi.mocked(telemetryApi.health).mockResolvedValue({ status: "ok",
    status_breakdown: { RUNNING: { points: 1, confirmed_duration_ms: 1000, duration_ratio: 1 },
      STOPPED: { points: 0, confirmed_duration_ms: 0, duration_ratio: 0 }, FAULT: { points: 0, confirmed_duration_ms: 0, duration_ratio: null } },
    fault_summary: { new_trigger_count: 0 }, alarm_summary: { new_trigger_count: 0 } });
});
it("automatically loads the inferred device and exact window with a visible provenance badge", async () => {
  render(<TelemetryChartPanel session={session} inferred={inferred} />);
  expect(await screen.findByRole("img", { name: "测试波形" })).toBeInTheDocument();
  expect(screen.getByText("已从对话自动识别 · sim_normal")).toBeInTheDocument();
  expect(telemetryApi.series).toHaveBeenCalledWith("sim_normal", expect.any(Array), inferred.window);
  expect(telemetryApi.health).toHaveBeenCalledWith("sim_normal", inferred.window);
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /信号选择/ }));
  fireEvent.click(await screen.findByRole("checkbox", { name: /torque_actual/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /actual_power/ }));
  expect(screen.getByRole("checkbox", { name: /inverter_temp/ })).toBeDisabled();
  await waitFor(() => expect(telemetryApi.series).toHaveBeenLastCalledWith("sim_normal", expect.arrayContaining(["torque_actual", "actual_power"]), inferred.window));
});
it("uses explicit session source and window ahead of inference", async () => {
  render(<TelemetryChartPanel session={{ ...session, default_source: "explicit", default_window_mode: "range", default_start_ms: 3000, default_end_ms: 4000 }} inferred={inferred} />);
  await screen.findByRole("img", { name: "测试波形" });
  expect(telemetryApi.series).toHaveBeenCalledWith("explicit", expect.any(Array), { start_ms: 3000, end_ms: 4000 });
  expect(screen.queryByText(/已从对话自动识别/)).not.toBeInTheDocument();
});
it("falls back to the inferred window for an explicitly selected device set to none", async () => {
  render(<TelemetryChartPanel session={{ ...session, default_source: "explicit" }} inferred={inferred} />);
  await screen.findByRole("img", { name: "测试波形" });
  expect(telemetryApi.series).toHaveBeenCalledWith("explicit", expect.any(Array), inferred.window);
});
it("keeps the empty state when neither session nor tools supply a window", () => {
  render(<TelemetryChartPanel session={{ ...session, default_source: "explicit" }} />);
  expect(screen.getByText("设置遥测上下文")).toBeInTheDocument();
  expect(telemetryApi.series).not.toHaveBeenCalled();
});
it("prefers the session window even when the device is inferred", async () => {
  render(<TelemetryChartPanel session={{ ...session, default_window_mode: "range", default_start_ms: 3000, default_end_ms: 4000 }} inferred={inferred} />);
  await screen.findByRole("img", { name: "测试波形" });
  expect(telemetryApi.series).toHaveBeenCalledWith("sim_normal", expect.any(Array), { start_ms: 3000, end_ms: 4000 });
});
it("prioritizes the archive device and Beijing window over both session and inference", async () => {
  render(<TelemetryChartPanel session={{ ...session, default_source: "explicit" }} diagnosis={diagnosis} inferred={inferred} />);
  await screen.findByRole("img", { name: "测试波形" });
  expect(telemetryApi.series).toHaveBeenCalledWith(diagnosis.table_name, expect.any(Array), {
    start_ms: Date.parse("2026-12-01T00:00:00Z"), end_ms: Date.parse("2026-12-01T01:00:00Z"),
  });
});

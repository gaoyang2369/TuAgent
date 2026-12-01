import { describe, expect, it } from "vitest";
import { recordWindow, sessionWindow } from "../TelemetryChartPanel";
import { toBeijingInput } from "../SessionContext";
import type { Session } from "../../api/types";
describe("Beijing time and telemetry context", () => {
  it("resolves archived half-open windows without depending on browser timezone", () => {
    expect(
      recordWindow("[2026-12-01T08:00:00+08:00, 2026-12-01T09:00:00+08:00)"),
    ).toEqual({
      start_ms: Date.parse("2026-12-01T00:00:00Z"),
      end_ms: Date.parse("2026-12-01T01:00:00Z"),
    });
    expect(recordWindow("2026-12-01 08:00:00 至 2026-12-01 09:00:00")).toEqual(
      recordWindow("[2026-12-01T08:00:00+08:00, 2026-12-01T09:00:00+08:00)"),
    );
    expect(toBeijingInput(Date.parse("2026-12-01T00:00:00Z"))).toBe(
      "2026-12-01T08:00",
    );
  });
  it("rejects missing, inverted and over-retention ranges", () => {
    expect(recordWindow("未指定")).toBeNull();
    expect(
      recordWindow("2026-12-01T09:00:00+08:00, 2026-12-01T08:00:00+08:00"),
    ).toBeNull();
    expect(
      recordWindow("2026-11-01T09:00:00+08:00, 2026-12-01T08:00:00+08:00"),
    ).toBeNull();
  });
  it("does not silently query one hour for a session set to none", () => {
    expect(
      sessionWindow({ default_window_mode: "none" } as Session),
    ).toBeNull();
    expect(
      sessionWindow({
        default_window_mode: "last_seconds",
        default_last_seconds: 300,
      } as Session),
    ).toEqual({ last_seconds: 300 });
    expect(
      sessionWindow({
        default_window_mode: "range",
        default_start_ms: 1,
        default_end_ms: 100,
      } as Session),
    ).toEqual({ start_ms: 1, end_ms: 100 });
  });
});

import { expect, it } from "vitest";
import { beijingTime, CHART_SIGNALS, decodeWord, formatDuration, formatNumber, isTrigger, MONITOR_DEVICES, normalizeUnit, PRESETS, SIGNAL_NAMES, SIGNALS, signalValue } from "../telemetrySignals";
import { monitorEvents } from "../../test/monitorFixtures";
it("provides 21 safe labels, 16 primary plot signals and the four grouped presets", () => {
  expect(SIGNAL_NAMES).toHaveLength(21); expect(CHART_SIGNALS).toHaveLength(16); expect(MONITOR_DEVICES).toHaveLength(4);
  expect(Object.values(SIGNALS).map((meta) => meta.label).join()).not.toMatch(/sim_|模拟|仿真/);
  expect(Object.values(PRESETS).map((preset) => preset.label)).toEqual(["综合核心", "电气母线", "速度转矩", "热态负载"]);
  expect(PRESETS.thermal.panels).toEqual([["motor_temp", "inverter_temp", "inverter_radiator_temp", "air_intake_temp"], ["motor_load_rate", "inverter_load_rate"]]);
  expect(normalizeUnit("degC")).toBe("°C"); expect(normalizeUnit("V")).toBe("V");
});
it.each([["control_word", "5247", "运行请求 (5247)"], ["control_word", 5246, "停止请求 (5246)"], ["status_word", 567, "运行 (567)"], ["status_word", 561, "停止 (561)"], ["status_word", 616, "故障 (616)"], ["status_word", "695", "运行 · 含警告位 (695)"], ["control_word", 12, "0xC (12)"]] as const)("decodes %s %s", (name, value, expected) => { expect(decodeWord(name, value)).toBe(expected); });
it("retains unknown data, invalid sentinels and formats duration / Beijing time", () => {
  for (const value of [null, undefined, NaN, "bad", -1]) expect(decodeWord("status_word", value)).toBe("—");
  expect(signalValue("air_intake_temp", -200)).toBeNull(); expect(signalValue("dc_voltage", Infinity)).toBeNull();
  expect(formatNumber(null)).toBe("—"); expect(formatNumber(0)).toBe("0");
  expect(formatDuration(78)).toBe("1m 18s"); expect(formatDuration(612480, true)).toBe("7 天 2 小时 8 分");
  expect(formatDuration(null)).toBe("—"); expect(beijingTime(0)).toBe("08:00:00");
  expect(isTrigger(monitorEvents().events.at(-1)!)).toBe(false);
});

import { expect, it } from "vitest";
import type { LineSeriesOption } from "echarts";
import { longMonitorChart, shortMonitorChart } from "../monitorChart";
import { PRESETS } from "../telemetrySignals";
import { monitorEvents, monitorHealth, monitorSeries } from "../../test/monitorFixtures";
it("builds linked short panels, a 10px state strip, explicit gaps, and boundary-safe overlays", () => {
  const events = monitorEvents().events, data = monitorSeries();
  data.points[2].motor_temp = null;
  const option = shortMonitorChart(data, events, PRESETS.core.panels);
  expect(option.axisPointer).toMatchObject({ link: [{ xAxisIndex: "all" }] });
  expect(option.grid).toEqual(expect.arrayContaining([expect.objectContaining({ height: 10 })]));
  expect(option.yAxis).toEqual(expect.arrayContaining([expect.objectContaining({ scale: true })]));
  const series = option.series as LineSeriesOption[];
  expect(series.find((s) => s.id === "motor_temp")?.data?.[2]).toEqual([data.points[2].timestamp_ms, null]);
  expect(series.slice(1).every((s) => s.connectNulls === false)).toBe(true);
  const overlaid = series.filter((s) => s.markLine);
  expect(overlaid).toHaveLength(2);
  for (const item of overlaid) {
    expect(item.markLine?.data).toHaveLength(3);
    expect(item.markLine?.data).not.toEqual(expect.arrayContaining([expect.objectContaining({ name: "F07900" })]));
    expect(item.markLine?.data).toEqual(expect.arrayContaining([expect.objectContaining({ name: "A07910", lineStyle: expect.objectContaining({ type: "dashed", color: "#B4690E" }) })]));
    expect(item.markArea?.data).toHaveLength(4);
    expect(item.markArea?.data?.[3]).toEqual([expect.objectContaining({ xAxis: data.requested_range.start_ms }), expect.anything()]);
    expect(item.markArea?.data?.[0]).toEqual([expect.anything(), { xAxis: events[0].last_observed.timestamp_ms }]);
  }
});
it("places code-change lines at the change, escapes codes, and shows active codes first in tooltip", () => {
  const data = monitorSeries(), events = monitorEvents().events;
  events[0] = { ...events[0], start_boundary: "code_change", code_change_at: events[0].trigger!, trigger: null, code: '<img src=x onerror="bad">' };
  const option = shortMonitorChart(data, events, PRESETS.motion.panels);
  const series = option.series as LineSeriesOption[];
  expect(series[1].lineStyle?.type).toBe("dashed");
  expect(series[1].markLine?.data?.[0]).toMatchObject({ xAxis: events[0].code_change_at!.timestamp_ms });
  const formatter = (option.tooltip as { formatter: (params: unknown) => string }).formatter;
  const html = formatter([{ value: [events[0].code_change_at!.timestamp_ms, 1] }]);
  expect(html).toMatch(/^<b style=/); expect(html).not.toContain("<img"); expect(html).toContain("&lt;img");
});
it("builds min/max envelopes with null gaps and event bars on matching timestamps", () => {
  const health = monitorHealth();
  health.trend_buckets!.signals.current_actual = { unit: "A", mean: [-2, null], min: [-3, null], max: [-1, null] };
  const option = longMonitorChart(health), series = option.series as LineSeriesOption[];
  const baseline = series.find((s) => s.id === "current_actual-min")!;
  const band = series.find((s) => s.id === "current_actual-range")!;
  expect(baseline.data?.[0]).toEqual([health.trend_buckets!.start_ms[0], -3]);
  expect(band.data?.[0]).toEqual([health.trend_buckets!.start_ms[0], 2]);
  expect(band.data?.[1]).toEqual([health.trend_buckets!.start_ms[1], null]);
  expect(band.stackStrategy).toBe("all"); expect(band.connectNulls).toBe(false);
  expect(series.find((s) => s.id === "fault_triggers")?.data?.[7]).toEqual([health.event_buckets![7].start_ms, 2]);
  expect(longMonitorChart({ ...health, trend_buckets: undefined }).title).toMatchObject({ text: "本时段暂无趋势数据" });
});
it("breaks missing raw samples, merges contiguous state segments, and excludes cleared codes", () => {
  const data = monitorSeries(), start = data.requested_range.start_ms;
  data.downsampled = false;
  data.points = [0, 3000, 12000].map((offset) => ({ ...data.points[0], status: "RUNNING", timestamp_ms: start + offset }));
  const events = monitorEvents().events;
  const option = shortMonitorChart(data, events, PRESETS.core.panels), series = option.series as LineSeriesOption[];
  expect(series[0].markArea?.data).toHaveLength(2);
  expect(series[1].data?.[2]).toEqual([start + 6000, null]);
  const formatter = (option.tooltip as { formatter: (params: unknown) => string }).formatter;
  expect(formatter([{ value: [events[1].clear!.timestamp_ms, 1] }])).not.toContain("A07910");
  const week = longMonitorChart(monitorHealth(start, start + 604800_000));
  const axes = week.xAxis as { axisLabel: { formatter: (time: number) => string } }[];
  expect(axes[0].axisLabel.formatter(start)).not.toBe(axes[0].axisLabel.formatter(start + 86400_000));
});
it("shows time ticks only at the bottom, horizontal code badges only on the first plot, and supports one signal", () => {
  const data = monitorSeries(), events = monitorEvents().events;
  const option = shortMonitorChart(data, events, PRESETS.core.panels);
  const axes = option.xAxis as { axisLabel: { show: boolean } }[];
  expect(axes.map((axis) => axis.axisLabel.show)).toEqual([false, false, true]);
  const marked = (option.series as LineSeriesOption[]).filter((s) => s.markLine);
  expect(marked[0].markLine?.data?.[0]).toMatchObject({ label: { show: true, rotate: 0, position: "end", borderRadius: 3 } });
  expect(marked[1].markLine?.data?.[0]).toMatchObject({ label: { show: false } });
  const longAxes = longMonitorChart(monitorHealth()).xAxis as { axisLabel: { show: boolean } }[];
  expect(longAxes.map((axis) => axis.axisLabel.show)).toEqual([false, false, true]);
  const single = shortMonitorChart(data, events, [["dc_voltage"], []]);
  expect(single.grid).toHaveLength(2); expect(single.xAxis).toHaveLength(2); expect(single.yAxis).toHaveLength(2);
  expect(single.series).toHaveLength(2);
  expect((single.xAxis as typeof axes).map((axis) => axis.axisLabel.show)).toEqual([false, true]);
});

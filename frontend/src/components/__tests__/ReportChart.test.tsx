import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ReportChart from "../ReportChart";
import { parseReportChart, reportChartOption, type ReportChartSpec } from "../../lib/reportChart";
vi.mock("../Chart", () => ({ default: ({ label }: { label: string }) => <div role="img" aria-label={label} /> }));
const donut: ReportChartSpec = { type: "donut", title: "运行状态", items: [
  { name: "运行", value: 3600.125, unit: "s", color: "#0f8a64" }, { name: "停机", value: 600, unit: "s" },
] };
const bar: ReportChartSpec = { type: "bar", title: "事件分布", xAxis: ["12-01 10:00", "12-01 11:00"],
  series: [{ name: "故障", data: [2, 0] }, { name: "报警", data: [null, 3] }] };
const line: ReportChartSpec = { type: "line", title: "sim_normal 趋势", subtitle: "五分钟均值", xAxis: ["10:00", "10:05"],
  yAxes: [{ name: "电压 / V", min: 0, max: 900 }, { name: "温度 / °C" }],
  series: [{ name: "母线电压", data: [562.43, null], unit: "V", area: true },
    { name: "电机温度", data: [41.92, 42.03], unit: "°C", yAxisIndex: 1 }],
  markLines: [{ yAxis: 800, label: "电压限值" }, { yAxis: 80, yAxisIndex: 1, label: "温度限值" }],
};
describe("controlled report schema", () => {
  it("accepts harmless labels, null optionals, empty axes, alternate temperature units and hex palette fallback", () => {
    const spec = parseReportChart(JSON.stringify({ type: "line", title: "温度 < 80 > 20", subtitle: null, yAxes: [],
      xAxis: ["10:00"], markLines: null, series: [
        { name: "A", data: [42], unit: "degC", color: "#abc", area: null, yAxisIndex: null },
        { name: "B", data: [43], unit: null }, { name: "C", data: [44], unit: "℃" },
      ] }));
    expect(spec).not.toBeNull();
    if (!spec || spec.type === "donut") throw new Error("missing line");
    expect(spec.yAxes).toBeUndefined();
    expect(spec.series!.map((item) => item.unit)).toEqual(["°C", "°C", "°C"]);
    expect(spec.series![0].color).toBeUndefined();
    expect(reportChartOption(spec).yAxis).toMatchObject([{ scale: true }]);
    for (const color of ["#abc", "#abcd", "#abcdef", "#abcdef12"]) {
      const parsed = parseReportChart(JSON.stringify({ ...donut, items: [{ name: "运行", value: 1, color }] }));
      expect(parsed).not.toBeNull();
      expect(parsed!.items![0].color).toBeUndefined();
    }
  });
  it("includes reference lines in automatic axis bounds and reserves dual-axis space", () => {
    const option = reportChartOption(line);
    expect(option.yAxis).toMatchObject([{ min: 0, max: 900, scale: false }, { scale: true }]);
    expect((option.yAxis as { max: number }[])[1].max).toBeGreaterThan(80);
    expect(option.grid).toMatchObject({ right: 64 });
    const low = reportChartOption({ type: "line", title: "电压", xAxis: ["t"],
      series: [{ name: "V", data: [560] }], markLines: [{ yAxis: 500 }] });
    expect((low.yAxis as { min: number }[])[0].min).toBeLessThan(500);
  });
  it("renders a friendly empty state for an all-zero donut", () => {
    render(<ReportChart raw={JSON.stringify({ ...donut, subtitle: "最近一小时", items: [{ name: "运行", value: 0 }] })} />);
    expect(screen.getByText("最近一小时")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("本时段暂无可绘制");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });
  it("inherits the donut group unit for omitted items and preserves exact tooltip values", () => {
    const parsed = parseReportChart(JSON.stringify({ ...donut, items: [
      { name: "运行", value: 12.5, unit: "h" }, { name: "停机", value: 0.25 },
    ] }))!;
    expect(parsed.items!.map((item) => item.unit)).toEqual(["h", "h"]);
    const tooltip = reportChartOption(parsed).tooltip as { formatter: (p: { dataIndex: number }) => string };
    expect(tooltip.formatter({ dataIndex: 1 })).toContain("0.25 h");
  });
  it.each([
    { values: [10, 20], mark: 5, lower: undefined },
    { values: [10, 20], mark: -5, lower: -5 },
    { values: [-10, -2], mark: -5, lower: undefined },
    { values: [-10, -2], mark: -20, lower: -20 },
    { values: [null, null], mark: 5, lower: undefined },
    { values: [null, null], mark: -5, lower: -5 },
  ])("preserves the automatic bar zero baseline for $values / $mark", ({ values, mark, lower }) => {
    const option = reportChartOption({ ...bar, series: [{ name: "事件", data: values }], markLines: [{ yAxis: mark }] });
    const axis = (option.yAxis as { min?: number; max?: number }[])[0];
    if (lower === undefined) expect(axis.min).toBeUndefined();
    else expect(axis.min).toBeLessThan(lower);
    expect(Number.isFinite(axis.max)).toBe(true);
    expect(axis.max).toBeGreaterThanOrEqual(0);
  });
  it.each(["bar", "line"] as const)("handles all-null %s data without infinite bounds", (type) => {
    for (const markLines of [undefined, [{ yAxis: 0 }], [{ yAxis: -5 }]]) {
      const option = reportChartOption({ type, title: "空序列", xAxis: ["t"], series: [{ name: "空值", data: [null] }], markLines });
      const axis = (option.yAxis as { min?: number; max?: number }[])[0];
      for (const bound of [axis.min, axis.max]) expect(bound === undefined || Number.isFinite(bound)).toBe(true);
      if (axis.min !== undefined && axis.max !== undefined) expect(axis.min).toBeLessThan(axis.max);
    }
  });
  it.each([donut, bar, line])("parses and renders $type without altering data", (spec) => {
    expect(parseReportChart(JSON.stringify(spec))).toEqual(spec);
    render(<ReportChart raw={JSON.stringify(spec)} />);
    expect(screen.getByRole("img")).toHaveAccessibleName(spec.type === "line" ? "1# 变频电机 趋势" : spec.title);
    expect(document.body).not.toHaveTextContent("sim_normal");
  });
  it("shows exact duration and computed proportion as canvas text, without rounding source data", () => {
    const option = reportChartOption(donut);
    expect(option.tooltip).toMatchObject({ renderMode: "richText", trigger: "item", confine: true });
    const tooltip = option.tooltip as { formatter: (p: { dataIndex: number }) => string };
    expect(tooltip.formatter({ dataIndex: 0 })).toBe("运行\n3600.125 s\n占比 85.71%");
    expect(option.series).toMatchObject([{ stillShowZeroSum: false, data: [{ value: 3600.125 }, { value: 600 }] }]);
  });
  it("preserves exact bar counts and nulls, and labels counts in 次", () => {
    const option = reportChartOption(bar);
    const series = option.series as { data: unknown[]; tooltip: { valueFormatter: (n: unknown) => string } }[];
    expect(series[1].data).toEqual([null, 3]);
    expect(series[0].tooltip.valueFormatter(2)).toBe("2 次");
    expect(series[1].tooltip.valueFormatter(null)).toBe("无数据");
  });
  it("binds thresholds to the correct axes and enables crosshair/legend without interpolating gaps", () => {
    const option = reportChartOption(line);
    expect(option.tooltip).toMatchObject({ trigger: "axis", axisPointer: { type: "cross" } });
    expect(option.legend).toMatchObject({ type: "scroll" });
    expect(option.series).toMatchObject([
      { yAxisIndex: 0, smooth: false, connectNulls: false, data: [562.43, null], areaStyle: { opacity: 0.1 }, markLine: { data: [{ yAxis: 800 }] } },
      { yAxisIndex: 1, data: [41.92, 42.03], markLine: { data: [{ yAxis: 80 }] } },
    ]);
    const series = option.series as { tooltip: { valueFormatter: (v: number) => string } }[];
    expect(series[1].tooltip.valueFormatter(42.03)).toBe("42.03 °C");
  });
  it.each([
    "null", "[]", '{"type":"line"', '{"type":"line","title":"x","formatter":"alert(1)"}',
    JSON.stringify({ ...donut, tooltip: { formatter: "function(){alert(1)}" } }),
    JSON.stringify({ ...donut, items: [{ name: "x", value: -1 }] }),
    JSON.stringify({ ...donut, items: [{ name: "x", value: 1, color: "url(javascript:alert(1))" }] }),
    JSON.stringify({ ...donut, items: [{ name: "x", value: 1, unit: "s" }, { name: "y", value: 1, unit: "h" }] }),
    JSON.stringify({ ...line, series: [{ name: "x", data: [1] }] }),
    JSON.stringify({ ...line, series: [{ name: "x", data: [1, "2"] }] }),
    JSON.stringify({ ...line, series: [{ name: "x", data: [1, 2], yAxisIndex: 2 }] }),
    JSON.stringify({ ...line, yAxes: [{}, {}, {}] }),
    JSON.stringify({ ...line, yAxes: [{ min: 10, max: 2 }] }),
    JSON.stringify({ ...line, markLines: [{ yAxis: 80, yAxisIndex: 2 }] }),
    JSON.stringify({ ...line, series: [{ name: "x", data: [1, 2], unit: "V" }, { name: "y", data: [1, 2], unit: "A" }] }),
    JSON.stringify({ ...bar, xAxis: Array(513).fill("x") }),
    '{"type":"donut","title":"x","items":[{"name":"x","value":1e999}]}',
    '{"type":"donut","title":"x","items":[{"name":"x","value":1}],"__proto__":{"polluted":true}}',
    JSON.stringify({ ...donut, items: [{ name: "{evil|x}", value: 1 }] }),
    JSON.stringify({ ...donut, title: "control\u001b" }),
  ])("rejects unsafe/malformed schema %s", (raw) => {
    expect(parseReportChart(raw)).toBeNull();
    render(<ReportChart raw={raw} />);
    expect(screen.getByRole("status")).toHaveTextContent("图表数据格式不完整或不受支持");
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(document.querySelector("script")).toBeNull();
  });
  it("shows a skeleton while incomplete, then safely degrades after streaming ends", () => {
    const { rerender, container } = render(<ReportChart raw={'{"type":"line"'} streaming />);
    expect(screen.getByRole("status")).toHaveTextContent("正在生成交互图表…");
    expect(container).not.toHaveTextContent('{"type"');
    rerender(<ReportChart raw={'{"type":"line"'} />);
    expect(screen.getByRole("status")).toHaveTextContent("图表数据格式不完整");
  });
});

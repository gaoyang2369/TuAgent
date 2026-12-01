import type { EChartsOption, SeriesOption } from "echarts";
import { displayDeviceText } from "./devices";
import type { Source } from "../api/types";

export interface ReportChartSpec {
  type: "donut" | "bar" | "line";
  title: string;
  subtitle?: string;
  items?: { name: string; value: number; unit?: string; color?: string }[];
  xAxis?: string[];
  yAxes?: { name?: string; min?: number; max?: number }[];
  series?: { name: string; data: (number | null)[]; unit?: string; yAxisIndex?: number; color?: string; area?: boolean }[];
  markLines?: { yAxis: number; yAxisIndex?: number; label?: string; color?: string }[];
}

export const reportColors = ["#2563eb", "#0f8a64", "#d97706", "#dc2626", "#64748b"];
const object = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const keys = (v: Record<string, unknown>, allowed: string[]) => Object.keys(v).every((key) => allowed.includes(key));
// Labels are plain canvas text. Braces are excluded to prevent ECharts rich-text tokens.
const label = (v: unknown): v is string => typeof v === "string" && !!v.trim() && v.length <= 200 && !/[{}]/.test(v) && ![...v].some((c) => c.charCodeAt(0) < 32 || (c.charCodeAt(0) >= 127 && c.charCodeAt(0) <= 159));
const number = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v) && Math.abs(v) <= 1e15;
const optional = (v: unknown, check: (value: unknown) => boolean) => v === undefined || check(v);
const color = (v: unknown) => typeof v === "string" && reportColors.includes(v.toLowerCase());
const array = (v: unknown, max: number): v is unknown[] => Array.isArray(v) && v.length > 0 && v.length <= max;
const nullableKeys = new Set(["subtitle", "unit", "min", "max", "color", "yAxisIndex", "area", "markLines", "yAxes", "label", "name"]);
function normalize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(normalize);
  if (!object(value)) return value;
  return Object.fromEntries(Object.entries(value).flatMap(([key, item]) => {
    if (item === null && nullableKeys.has(key) || key === "yAxes" && Array.isArray(item) && item.length === 0) return [];
    if (key === "color" && typeof item === "string" && /^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(item)) {
      return reportColors.includes(item.toLowerCase()) ? [[key, item.toLowerCase()]] : [];
    }
    if (key === "unit" && typeof item === "string" && ["degC", "℃", "°C"].includes(item.trim())) return [[key, "°C"]];
    return [[key, normalize(item)]];
  }));
}

/** Validate JSON only; never spread model-supplied objects into ECharts options. */
export function parseReportChart(raw: string): ReportChartSpec | null {
  if (raw.length > 128_000) return null;
  let v: unknown;
  try { v = normalize(JSON.parse(raw)); } catch { return null; }
  if (!object(v) || !label(v.title) || !optional(v.subtitle, label)) return null;
  if (v.type === "donut") {
    if (!keys(v, ["type", "title", "subtitle", "items"]) || !array(v.items, 24)) return null;
    if (!v.items.every((item) => object(item) && keys(item, ["name", "value", "unit", "color"]) &&
      label(item.name) && number(item.value) && item.value >= 0 && optional(item.unit, label) && optional(item.color, color))) return null;
    const items = v.items as NonNullable<ReportChartSpec["items"]>;
    const units = new Set(items.map((item) => item.unit).filter((unit) => unit !== undefined));
    if (new Set(items.map((item) => item.name)).size !== items.length || units.size > 1) return null;
    const unit = [...units][0];
    if (unit) items.forEach((item) => { item.unit ??= unit; });
  } else if (v.type === "bar" || v.type === "line") {
    if (!keys(v, ["type", "title", "subtitle", "xAxis", "yAxes", "series", "markLines"]) ||
      !array(v.xAxis, 512) || !v.xAxis.every(label) || !array(v.series, 8)) return null;
    if (v.yAxes !== undefined && (!array(v.yAxes, 2) || !v.yAxes.every((axis) => object(axis) &&
      keys(axis, ["name", "min", "max"]) && optional(axis.name, label) && optional(axis.min, number) &&
      optional(axis.max, number) && !(number(axis.min) && number(axis.max) && axis.min >= axis.max)))) return null;
    const axisCount = Array.isArray(v.yAxes) ? v.yAxes.length : 1;
    const axisIndex = (index: unknown) => Number.isInteger(index) && Number(index) >= 0 && Number(index) < axisCount;
    const length = v.xAxis.length;
    if (!v.series.every((s) => object(s) && keys(s, ["name", "data", "unit", "yAxisIndex", "color", "area"]) &&
      label(s.name) && Array.isArray(s.data) && s.data.length === length && s.data.every((n) => n === null || number(n)) &&
      optional(s.unit, label) && optional(s.yAxisIndex, axisIndex) && optional(s.color, color) && optional(s.area, (a) => typeof a === "boolean"))) return null;
    const series = v.series as NonNullable<ReportChartSpec["series"]>;
    if (new Set(series.map((s) => s.name)).size !== series.length) return null;
    // Different units must not share an axis; an unused axis cannot host a threshold.
    for (let axis = 0; axis < axisCount; axis++) {
      const members = series.filter((s) => (s.yAxisIndex ?? 0) === axis);
      const units = new Set(members.map((s) => s.unit).filter((unit) => unit !== undefined));
      if (units.size > 1) return null;
      const unit = [...units][0];
      if (unit) members.forEach((s) => { s.unit ??= unit; });
    }
    if (v.markLines !== undefined && (!Array.isArray(v.markLines) || v.markLines.length > 16 || !v.markLines.every((m) =>
      object(m) && keys(m, ["yAxis", "yAxisIndex", "label", "color"]) && number(m.yAxis) &&
      optional(m.yAxisIndex, axisIndex) && optional(m.label, label) && optional(m.color, color) &&
      series.some((s) => (s.yAxisIndex ?? 0) === (m.yAxisIndex ?? 0))))) return null;
  } else return null;
  return v as unknown as ReportChartSpec;
}

export function reportChartOption(spec: ReportChartSpec, sources: Source[] = []): EChartsOption {
  const text = (value: string) => displayDeviceText(value, sources);
  const exactValue = (value: unknown, unit = "") => value === null || value === undefined || value === "-" ? "无数据" : `${String(value)}${unit ? ` ${text(unit)}` : ""}`;
  const base: EChartsOption = {
    animation: false,
    color: reportColors,
    textStyle: { fontFamily: "ui-monospace, SFMono-Regular, Consolas, monospace", color: "#64748b" },
    legend: { type: "scroll", bottom: 0, left: "center", textStyle: { color: "#64748b" } },
    tooltip: { confine: true, renderMode: "richText", textStyle: { fontFamily: "monospace" } },
  };
  if (spec.type === "donut") {
    const items = spec.items!;
    const total = items.reduce((sum, item) => sum + item.value, 0);
    return { ...base, tooltip: { ...base.tooltip, trigger: "item", formatter: (params) => {
      const p = Array.isArray(params) ? params[0] : params;
      const item = items[p.dataIndex];
      if (!item) return "";
      return `${text(item.name)}\n${exactValue(item.value, item.unit)}\n占比 ${total ? `${(item.value / total * 100).toFixed(2)}%` : "无法计算"}`;
    } }, series: [{ type: "pie", radius: ["48%", "70%"], center: ["50%", "45%"], stillShowZeroSum: false,
      label: { show: false }, emphasis: { scale: true },
      data: items.map((item) => ({ name: text(item.name), value: item.value, itemStyle: { color: item.color } })),
    }] };
  }
  const inputs = spec.series!;
  const axes = spec.yAxes ?? [{}];
  const series: SeriesOption[] = inputs.map((s, index) => {
    const axis = s.yAxisIndex ?? 0;
    // Each reference is attached once to its own axis, never duplicated per signal.
    const marks = inputs.findIndex((item) => (item.yAxisIndex ?? 0) === axis) === index ?
      spec.markLines?.filter((m) => (m.yAxisIndex ?? 0) === axis) : [];
    return {
      type: spec.type === "bar" ? "bar" : "line", name: text(s.name), data: s.data,
      yAxisIndex: axis, itemStyle: { color: s.color },
      ...(spec.type === "line" ? { smooth: false, connectNulls: false, showSymbol: s.data.length <= 32,
        ...(s.area ? { areaStyle: { opacity: 0.1 } } : {}) } : { barMaxWidth: 28 }),
      tooltip: { valueFormatter: (value) => exactValue(value, s.unit ?? (spec.type === "bar" ? "次" : "")) },
      markLine: marks?.length ? { silent: true, symbol: "none", data: marks.map((m) => ({
        yAxis: m.yAxis, name: text(m.label ?? "警戒参考"), lineStyle: { color: m.color ?? "#dc2626", type: "dashed" },
        label: { position: "insideEndTop", formatter: () => `${text(m.label ?? "警戒参考")} ${m.yAxis}` },
      })) } : undefined,
    };
  });
  return { ...base,
    grid: { left: 12, right: axes.length > 1 ? 64 : 16, top: 42, bottom: 66, containLabel: true },
    tooltip: { ...base.tooltip, trigger: "axis", axisPointer: { type: spec.type === "line" ? "cross" : "shadow" } },
    xAxis: { type: "category", data: spec.xAxis!.map(text), boundaryGap: spec.type === "bar", axisLabel: { hideOverlap: true } },
    yAxis: axes.map((axis, index) => {
      const values = inputs.filter((s) => (s.yAxisIndex ?? 0) === index).flatMap((s) => s.data).filter((v): v is number => v !== null);
      const marks = spec.markLines?.filter((m) => (m.yAxisIndex ?? 0) === index).map((m) => m.yAxis) ?? [];
      const bounds = [...values, ...marks, ...(spec.type === "bar" || !values.length ? [0] : [])];
      const min = Math.min(...bounds), max = Math.max(...bounds);
      const padding = Math.max(1, max - min) * 0.05;
      return { type: "value", name: text(axis.name ?? inputs.find((s) => (s.yAxisIndex ?? 0) === index)?.unit ?? ""),
        scale: spec.type === "line" && axis.min === undefined,
        min: axis.min ?? (marks.length && Math.min(...marks) < Math.min(...values, ...(spec.type === "bar" || !values.length ? [0] : [])) ? min - padding : undefined),
        max: axis.max ?? (marks.length ? Math.max(max, axis.min ?? max) + padding : undefined),
        splitLine: { show: index === 0, lineStyle: { color: "#e2e8f0", type: "dashed" } } };
    }),
    series,
  };
}

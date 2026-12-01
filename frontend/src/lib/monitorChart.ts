import type { EChartsOption, LineSeriesOption, YAXisComponentOption } from "echarts";
import type { Health, Series, TelemetryEvent } from "../api/types";
import { beijingTime, eventEnd, eventStart, formatNumber, isTrigger, normalizeUnit, SIGNALS, signalValue, type SignalName } from "./telemetrySignals";

const palette = ["#2563EB", "#0F8A64", "#7C5CBF", "#B4690E", "#C93636", "#397E9B"];
const fault = "#C93636", alarm = "#B4690E";
const mono = '"JetBrains Mono", "Cascadia Code", monospace';
const escape = (value: string) => value.replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]!);
const common = {
  animation: false,
  textStyle: { fontFamily: '"Inter", "Microsoft YaHei", sans-serif', color: "#526075", fontSize: 11 },
  axisPointer: { link: [{ xAxisIndex: "all" as const }] },
};
function xAxis(index: number, start: number, end: number, show = true) {
  return { type: "time" as const, gridIndex: index, min: start, max: end, axisLine: { lineStyle: { color: "#E5E9F0" } },
    axisTick: { show: false }, axisLabel: { show, hideOverlap: true, fontFamily: mono, formatter: (value: number) => end - start >= 86400_000 ? beijingTime(value, true).slice(5, 10) : beijingTime(value).slice(0, 5) }, splitLine: { show: false } };
}
function numericAxis(unit: string, gridIndex: number, position: "left" | "right", offset = 0): YAXisComponentOption {
  return { type: "value", gridIndex, name: normalizeUnit(unit), scale: true, position, offset, splitNumber: 3,
    axisLabel: { fontFamily: mono, fontSize: 10 }, nameTextStyle: { fontFamily: mono },
    splitLine: { show: position === "left", lineStyle: { color: "#EEF1F6" } } };
}
function overlays(events: TelemetryEvent[], start: number, end: number, labels: boolean): Pick<LineSeriesOption, "markLine" | "markArea"> {
  return {
    markLine: { silent: true, symbol: ["none", "none"], animation: false,
      data: events.filter((event) => isTrigger(event) && eventStart(event) >= start && eventStart(event) < end).map((event) => ({
        xAxis: eventStart(event), name: event.code,
        label: { show: labels, formatter: escape(event.code), position: "end", rotate: 0, distance: 6, padding: [2, 4], borderRadius: 3, backgroundColor: event.code_field === "fault_code" ? "#FCEDED" : "#FFF4E1", fontSize: 10, fontFamily: mono, color: event.code_field === "fault_code" ? fault : alarm },
        lineStyle: { color: event.code_field === "fault_code" ? fault : alarm, type: event.code_field === "fault_code" ? "solid" : "dashed", width: 1.2 },
      })) },
    markArea: { silent: true, animation: false, label: { show: false }, data: events.filter((event) => eventEnd(event) >= start && eventStart(event) < end).map((event) => [
      { xAxis: Math.max(start, eventStart(event)), itemStyle: { color: event.code_field === "fault_code" ? "rgba(201,54,54,0.08)" : "rgba(180,105,14,0.08)" } },
      { xAxis: Math.min(end, eventEnd(event)) },
    ]) },
  };
}
export function shortMonitorChart(data: Series, events: TelemetryEvent[], panels: [SignalName[], SignalName[]]): EChartsOption {
  const { start_ms: start, end_ms: end } = data.requested_range;
  const activePanels = panels.filter((fields) => fields.length);
  const axes = Array.from({ length: activePanels.length + 1 }, (_, i) => i);
  const yAxes: YAXisComponentOption[] = [{ type: "value", gridIndex: 0, min: 0, max: 1, show: false }];
  const segments: { start: number; end: number; color: string }[] = [];
  const colors: Record<string, string> = { RUNNING: "#0F8A64", STOPPED: "#D3DAE5", FAULT: fault };
  data.points.forEach((point, index) => {
    const color = colors[String(point.status)];
    if (!color) return;
    const next = data.points[index + 1]?.timestamp_ms ?? Math.min(end, point.timestamp_ms + 3000);
    const until = data.downsampled ? next : Math.min(next, point.timestamp_ms + 3000);
    const previous = segments.at(-1);
    if (previous?.color === color && previous.end === point.timestamp_ms) previous.end = until;
    else segments.push({ start: point.timestamp_ms, end: until, color });
  });
  const series: LineSeriesOption[] = [{ id: "operating-state", name: "运行状态", type: "line", xAxisIndex: 0, yAxisIndex: 0, data: [],
    markArea: { silent: true, label: { show: false }, data: segments.map((segment) => [{ xAxis: segment.start, yAxis: 0, itemStyle: { color: segment.color } }, { xAxis: segment.end, yAxis: 1 }]) } }];
  const names: string[] = [];
  activePanels.forEach((fields, panel) => {
    const units = [...new Set(fields.map((field) => SIGNALS[field].unit))];
    const offset = yAxes.length;
    units.forEach((unit, index) => yAxes.push(numericAxis(unit, panel + 1, index % 2 ? "right" : "left", index >= 2 ? 35 : 0)));
    fields.forEach((field, index) => {
      const meta = SIGNALS[field], name = `${meta.label} (${meta.unit})`;
      names.push(name);
      series.push({ id: field, name, type: "line", xAxisIndex: panel + 1, yAxisIndex: offset + units.indexOf(meta.unit),
        data: data.points.flatMap((point, i) => {
          const previous = data.points[i - 1];
          const gap = !data.downsampled && previous && point.timestamp_ms - previous.timestamp_ms > 3000;
          return [...(gap ? [[previous.timestamp_ms + 3000, null]] : []), [point.timestamp_ms, signalValue(field, point[field])]];
        }),
        showSymbol: false, connectNulls: false, smooth: false, color: palette[(panel * 2 + index) % palette.length],
        lineStyle: { width: 1.7, type: field.endsWith("setpoint") ? "dashed" : "solid" },
        ...(index === 0 ? overlays(events, start, end, panel === 0) : {}),
      });
    });
  });
  const points = new Map(data.points.map((point) => [point.timestamp_ms, point]));
  return { ...common,
    grid: [{ left: 60, right: 55, top: 48, height: 10 }, ...activePanels.map((_, i) => ({ left: 60, right: 55, top: i ? "57%" : 95, height: activePanels.length === 1 ? "64%" : i ? "27%" : "28%" }))],
    legend: { data: names, type: "scroll", top: 8, left: 12, right: 12, itemWidth: 16, textStyle: { fontSize: 11 } },
    xAxis: axes.map((i) => xAxis(i, start, end, i === activePanels.length)), yAxis: yAxes,
    tooltip: { trigger: "axis", confine: true, extraCssText: "max-width:280px;white-space:normal;font-variant-numeric:tabular-nums", formatter: (raw) => {
      const params = Array.isArray(raw) ? raw : [raw];
      const param = params.find((p) => Array.isArray(p.value));
      const timestamp = param && Array.isArray(param.value) ? Number(param.value[0]) : NaN;
      if (!Number.isFinite(timestamp)) return "";
      const active = events.filter((event) => eventStart(event) <= timestamp && (event.clear || event.changed_to_at ? timestamp < eventEnd(event) : timestamp <= eventEnd(event)));
      const header = active.map((event) => `<b style="color:${event.code_field === "fault_code" ? fault : alarm}">${event.code_field === "fault_code" ? "故障" : "报警"} ${escape(event.code)}</b>`).join(" · ");
      const point = points.get(timestamp);
      return [header, beijingTime(timestamp, true), ...panels.flat().map((field) => `${SIGNALS[field].label} &nbsp; ${formatNumber(signalValue(field, point?.[field]), 2)} ${SIGNALS[field].unit}`)].filter(Boolean).join("<br/>");
    } },
    dataZoom: [{ type: "inside", xAxisIndex: axes, filterMode: "none" }, { type: "slider", xAxisIndex: axes, bottom: 12, height: 18, borderColor: "#E5E9F0", filterMode: "none" }],
    series,
  };
}

export function longMonitorChart(health: Health): EChartsOption {
  const buckets = health.trend_buckets;
  if (!buckets?.start_ms.length) return { ...common, title: { text: "本时段暂无趋势数据", left: "center", top: "center", textStyle: { fontSize: 13, fontWeight: "normal", color: "#7D8B9F" } } };
  const start = buckets.start_ms[0], end = buckets.start_ms.at(-1)! + buckets.bucket_seconds * 1000;
  const yAxes: YAXisComponentOption[] = [], series: NonNullable<EChartsOption["series"]> = [];
  const fields = ["dc_voltage", "speed_actual", "current_actual", "motor_temp"] as const;
  const names: string[] = [];
  fields.forEach((field, index) => {
    const values = buckets.signals[field];
    if (!values) return;
    const panel = Math.floor(index / 2), axis = yAxes.length, color = palette[index];
    yAxes.push(numericAxis(values.unit, panel, index % 2 ? "right" : "left"));
    const name = `${SIGNALS[field].label} (${normalizeUnit(values.unit)})`;
    names.push(name);
    const baseline = buckets.start_ms.map((time, i) => [time, signalValue(field, values.min[i])]);
    const spread = buckets.start_ms.map((time, i) => {
      const lo = signalValue(field, values.min[i]), hi = signalValue(field, values.max[i]);
      return [time, lo === null || hi === null ? null : Math.max(0, hi - lo)];
    });
    series.push({ id: `${field}-min`, name: `${name}下界`, type: "line", xAxisIndex: panel, yAxisIndex: axis,
      data: baseline, stack: field, stackStrategy: "all", symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { opacity: 0 }, tooltip: { show: false }, silent: true, connectNulls: false });
    series.push({ id: `${field}-range`, name: `${name}包络`, type: "line", xAxisIndex: panel, yAxisIndex: axis,
      data: spread, stack: field, stackStrategy: "all", symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color, opacity: 0.09 }, tooltip: { show: false }, silent: true, connectNulls: false });
    series.push({ id: field, name, type: "line", color, xAxisIndex: panel, yAxisIndex: axis,
      data: buckets.start_ms.map((time, i) => [time, signalValue(field, values.mean[i])]), showSymbol: false, connectNulls: false, lineStyle: { width: 1.8 } });
  });
  const eventAxis = yAxes.length;
  yAxes.push({ ...numericAxis("次", 2, "left"), min: 0, minInterval: 1, scale: false });
  for (const [name, key, color] of [["故障", "fault_triggers", fault], ["报警", "alarm_triggers", alarm]] as const) {
    series.push({ id: key, name, type: "bar", color, xAxisIndex: 2, yAxisIndex: eventAxis, barMaxWidth: 16,
      data: (health.event_buckets ?? []).map((bucket) => [bucket.start_ms, bucket[key]]) });
  }
  return { ...common,
    grid: [{ left: 60, right: 55, top: 65, height: "23%" }, { left: 60, right: 55, top: "42%", height: "23%" }, { left: 60, right: 55, top: "77%", height: "14%" }],
    legend: { data: [...names, "故障", "报警"], top: 8, type: "scroll", left: 12, right: 12, itemWidth: 16 },
    xAxis: [xAxis(0, start, end, false), xAxis(1, start, end, false), xAxis(2, start, end)], yAxis: yAxes,
    tooltip: { trigger: "axis", confine: true, formatter: (raw) => {
      const params = Array.isArray(raw) ? raw : [raw], param = params.find((p) => Array.isArray(p.value));
      const timestamp = param && Array.isArray(param.value) ? Number(param.value[0]) : NaN;
      const index = buckets.start_ms.indexOf(timestamp);
      if (index < 0) return "";
      const bucket = health.event_buckets?.[index];
      return [beijingTime(timestamp, true), ...fields.flatMap((field) => {
        const v = buckets.signals[field];
        return v ? [`${SIGNALS[field].label} &nbsp; 均 ${formatNumber(signalValue(field, v.mean[index]), 2)} / 谷 ${formatNumber(signalValue(field, v.min[index]), 2)} / 峰 ${formatNumber(signalValue(field, v.max[index]), 2)} ${escape(normalizeUnit(v.unit))}`] : [];
      }), `故障 ${bucket?.fault_triggers ?? 0} · 报警 ${bucket?.alarm_triggers ?? 0}`].join("<br/>");
    } }, series,
  };
}

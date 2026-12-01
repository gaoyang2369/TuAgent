import { useMemo } from "react";
import Chart from "./Chart";
import { parseReportChart, reportChartOption } from "../lib/reportChart";
import { displayDeviceText } from "../lib/devices";
import type { Source } from "../api/types";
const emptySources: Source[] = [];

export default function ReportChart({ raw, streaming = false, fenceClosed = true, sources = emptySources }: {
  raw: string; streaming?: boolean; fenceClosed?: boolean; sources?: Source[];
}) {
  const spec = useMemo(() => parseReportChart(raw), [raw]);
  const option = useMemo(() => spec ? reportChartOption(spec, sources) : null, [spec, sources]);
  if (streaming && (!fenceClosed || !spec)) return <div className="report-chart-skeleton" role="status" aria-busy="true">
    <span>正在生成交互图表…</span><div aria-hidden="true" />
  </div>;
  if (!spec || !option) return <p className="report-chart-fallback" role="status">图表数据格式不完整或不受支持，请参阅正文数据。</p>;
  if (spec.type === "donut" && spec.items!.every((item) => item.value === 0)) return <figure className="report-chart">
    <figcaption><strong>{displayDeviceText(spec.title, sources)}</strong>{spec.subtitle && <small>{displayDeviceText(spec.subtitle, sources)}</small>}</figcaption>
    <p className="report-chart-empty" role="status">本时段暂无可绘制的状态时长或占比。</p>
  </figure>;
  return <figure className="report-chart">
    <figcaption><strong>{displayDeviceText(spec.title, sources)}</strong>{spec.subtitle && <small>{displayDeviceText(spec.subtitle, sources)}</small>}</figcaption>
    <Chart option={option} label={displayDeviceText(spec.title, sources)} height={320} />
  </figure>;
}

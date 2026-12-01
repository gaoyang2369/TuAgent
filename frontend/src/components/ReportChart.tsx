import { useMemo } from "react";
import Chart from "./Chart";
import { parseReportChart, reportChartOption } from "../lib/reportChart";
import { displayDeviceText } from "../lib/devices";

export default function ReportChart({ raw, streaming = false, fenceClosed = true }: {
  raw: string; streaming?: boolean; fenceClosed?: boolean;
}) {
  const spec = useMemo(() => parseReportChart(raw), [raw]);
  const option = useMemo(() => spec ? reportChartOption(spec) : null, [spec]);
  if (streaming && (!fenceClosed || !spec)) return <div className="report-chart-skeleton" role="status" aria-busy="true">
    <span>正在生成交互图表…</span><div aria-hidden="true" />
  </div>;
  if (!spec || !option) return <p className="report-chart-fallback" role="status">图表数据格式不完整或不受支持，请参阅正文数据。</p>;
  return <figure className="report-chart">
    <figcaption><strong>{displayDeviceText(spec.title)}</strong>{spec.subtitle && <small>{displayDeviceText(spec.subtitle)}</small>}</figcaption>
    <Chart option={option} label={displayDeviceText(spec.title)} height={320} />
  </figure>;
}

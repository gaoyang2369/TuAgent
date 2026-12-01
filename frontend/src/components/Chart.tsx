import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { LineChart, BarChart, PieChart } from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkPointComponent,
  MarkAreaComponent,
  AxisPointerComponent,
  TitleComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsOption } from "echarts";
echarts.use([
  LineChart,
  BarChart,
  PieChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkPointComponent,
  MarkAreaComponent,
  AxisPointerComponent,
  TitleComponent,
  CanvasRenderer,
]);
export default function Chart({
  option,
  label,
  height = 360,
  onDataZoom,
  onChartClick,
  zoomRange,
}: {
  option: EChartsOption;
  label: string;
  height?: number;
  onDataZoom?: (event: unknown) => void;
  onChartClick?: (event: ChartClick) => void;
  zoomRange?: { start_ms: number; end_ms: number } | null;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const instance = useRef<echarts.EChartsType | null>(null);
  useEffect(() => {
    const chart = echarts.init(ref.current!);
    instance.current = chart;
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(ref.current!);
    return () => {
      observer.disconnect();
      instance.current = null;
      chart.dispose();
    };
  }, []);
  useEffect(() => {
    instance.current?.setOption(option, true);
  }, [option]);
  useEffect(() => {
    const chart = instance.current;
    if (!chart || !onDataZoom) return;
    chart.on("datazoom", onDataZoom);
    return () => { chart.off("datazoom", onDataZoom); };
  }, [onDataZoom]);
  useEffect(() => {
    const chart = instance.current;
    if (!chart || !onChartClick) return;
    const click = (event: unknown) => onChartClick(event as ChartClick);
    chart.on("click", click);
    return () => { chart.off("click", click); };
  }, [onChartClick]);
  useEffect(() => {
    if (zoomRange === undefined) return;
    instance.current?.dispatchAction({ type: "dataZoom", ...(zoomRange ? { startValue: zoomRange.start_ms, endValue: zoomRange.end_ms } : { start: 0, end: 100 }) }, { silent: true });
  }, [zoomRange, option]);
  return (
    <div
      className="chart"
      role="img"
      aria-label={label}
      ref={ref}
      style={{ height }}
    />
  );
}

export interface ChartClick { seriesType?: string; seriesId?: string; dataIndex?: number; value?: unknown }

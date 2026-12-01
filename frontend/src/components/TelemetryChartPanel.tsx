import { useCallback, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import type { EChartsOption } from "echarts";
import { telemetryApi } from "../api/telemetry";
import type { Session, TimeWindow, DiagnosisDetail } from "../api/types";
import { Badge, Empty, ErrorNotice, Loading, useAsync } from "./ui";
import Chart from "./Chart";
import { Popover } from "./primitives";
export function recordWindow(value: string): TimeWindow | null {
  const times = value.match(
    /\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:\+08:00|Z)?/g,
  );
  if (times?.length !== 2) return null;
  const [start_ms, end_ms] = times.map((time) =>
    Date.parse(
      time.includes("+") || time.endsWith("Z")
        ? time
        : time.replace(" ", "T") + "+08:00",
    ),
  );
  return Number.isFinite(start_ms) &&
    end_ms > start_ms &&
    end_ms - start_ms <= 604800000
    ? { start_ms, end_ms }
    : null;
}
export function sessionWindow(session: Session): TimeWindow | null {
  if (session.default_window_mode === "none") return null;
  return session.default_window_mode === "range"
    ? { start_ms: session.default_start_ms!, end_ms: session.default_end_ms! }
    : { last_seconds: session.default_last_seconds! };
}
const defaults = ["dc_voltage", "speed_actual", "current_actual", "motor_temp"];
// NumericField plus system_run_time in the backend series contract.
const numericSignals = new Set([
  ...defaults,
  "speed_setpoint",
  "torque_setpoint",
  "torque_actual",
  "air_intake_temp",
  "inverter_temp",
  "actual_power",
  "field_current",
  "torque_current",
  "inverter_radiator_temp",
  "inverter_load_rate",
  "motor_load_rate",
  "pulse_frequency",
  "motor_power",
  "feedback_power",
  "system_run_time",
]);
export default function TelemetryChartPanel({
  session,
  diagnosis,
  inferred,
}: {
  session: Session;
  diagnosis?: DiagnosisDetail;
  inferred?: { tableName: string; window: TimeWindow } | null;
}) {
  const table = diagnosis?.table_name || session.default_source || inferred?.tableName;
  const automatic = !diagnosis?.table_name && !session.default_source && !!inferred;
  const window = useMemo(
    () =>
      (diagnosis && recordWindow(diagnosis.requested_range_beijing)) ||
      (session.default_source || diagnosis?.table_name ? sessionWindow(session) : inferred?.window ?? null),
    [diagnosis, session, inferred],
  );
  if (!table || !window)
    return (
      <Empty title="设置遥测上下文">
        请选择设备源与有效时间窗口，随后加载波形。
      </Empty>
    );
  return (
    <TelemetryData
      key={table}
      table={table}
      automatic={automatic}
      window={window}
      fallback={!!diagnosis && !recordWindow(diagnosis.requested_range_beijing)}
    />
  );
}
function TelemetryData({
  table,
  window,
  fallback,
  automatic,
}: {
  table: string;
  window: TimeWindow;
  fallback: boolean;
  automatic: boolean;
}) {
  const metadata = useAsync(
    useCallback(() => telemetryApi.metadata(table), [table]),
  );
  const [fields, setFields] = useState(defaults);
  const result = useAsync(
    useCallback(async () => {
      const end_ms = window.end_ms ?? Date.now(),
        start_ms =
          window.start_ms ?? end_ms - (window.last_seconds || 3600) * 1000;
      const bounds = { start_ms, end_ms };
      const [series, health] = await Promise.allSettled([
        telemetryApi.series(table, fields, bounds),
        telemetryApi.health(table, bounds),
      ]);
      if (series.status === "rejected") throw series.reason;
      return {
        series: series.value,
        health: health.status === "fulfilled" ? health.value : undefined,
        healthError:
          health.status === "rejected" ? (health.reason as unknown) : undefined,
      };
    }, [table, fields, window]),
  );
  const series = result.data?.series;
  const option = useMemo<EChartsOption>(() => {
    if (!series) return {};
    return {
      color: ["#2563eb", "#0d9488", "#9333ea", "#d97706", "#dc2626", "#64748b"],
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "cross" },
        confine: true,
      },
      grid: series.fields.map((_, i) => ({
        top: 30 + i * 155,
        left: 62,
        right: 24,
        height: 100,
      })),
      xAxis: series.fields.map((_, i) => ({
        type: "time" as const,
        gridIndex: i,
        splitNumber: 3,
        axisLabel: {
          hideOverlap: true,
          fontSize: 10,
          formatter: (value: number) =>
            new Date(value).toLocaleTimeString("zh-CN", {
              timeZone: "Asia/Shanghai",
              hour12: false,
            }),
        },
      })),
      yAxis: series.fields.map((field, i) => ({
        type: "value" as const,
        gridIndex: i,
        name: `${field.name} (${field.unit})`,
        scale: true,
        nameTextStyle: { align: "left" as const },
      })),
      dataZoom: [
        { type: "inside", xAxisIndex: series.fields.map((_, i) => i) },
        {
          type: "slider",
          xAxisIndex: series.fields.map((_, i) => i),
          bottom: 5,
        },
      ],
      series: series.fields.map((field, i) => ({
        name: `${field.name} (${field.unit})`,
        type: "line" as const,
        xAxisIndex: i,
        yAxisIndex: i,
        showSymbol: false,
        connectNulls: false,
        lineStyle: { width: 1.5 },
        data: series.points.map((p) => [p.timestamp_ms, p[field.name]]),
        markLine: {
          symbol: "none",
          label: { show: i === 0, position: "insideEndTop" },
          data: series.fault_markers.map((marker) => ({
            xAxis: marker.timestamp_ms,
            name: marker.code,
            label: { formatter: marker.code },
            lineStyle: {
              color: marker.code_field === "fault_code" ? "#dc2626" : "#d97706",
              type: "dashed" as const,
            },
          })),
        },
      })),
    } as EChartsOption;
  }, [series]);
  return (
    <div className="panel-content">
      <div className="panel-actions">
        <h3>实时遥测</h3>
        <button disabled={result.loading} onClick={result.reload}>
          <RefreshCw size={15} />
          刷新
        </button>
      </div>
      {automatic ? <Badge>已从对话自动识别 · {table}</Badge> : <p className="muted mono">{table}</p>}
      {fallback && (
        <p className="notice">归档窗口无法解析，当前图表使用会话时间窗。</p>
      )}
      <ErrorNotice error={metadata.error} />
      <Popover className="signal-popover" trigger={(props) => <button {...props} className="signal-trigger">信号选择 (已选 {fields.length}/6) ▾</button>}>
      <fieldset className="signal-picker">
        <legend>信号选择（1–6 项）</legend>
        {metadata.data?.fields
          .filter((field) => numericSignals.has(field.field_name))
          .map((field) => (
            <label key={field.field_name}>
              <input
                type="checkbox"
                checked={fields.includes(field.field_name)}
                disabled={
                  fields.includes(field.field_name)
                    ? fields.length === 1
                    : fields.length >= 6
                }
                onChange={(e) =>
                  setFields(
                    e.target.checked
                      ? [...fields, field.field_name]
                      : fields.filter((f) => f !== field.field_name),
                  )
                }
              />
              <span title={field.field_name}>
                {field.description || field.field_name}{" "}
                <small>{field.canonical_unit}</small>
              </span>
            </label>
          ))}
      </fieldset>
      </Popover>
      <ErrorNotice error={result.error} />
      {result.loading && <Loading />}
      {result.data && (
        <>
          <ErrorNotice error={result.data.healthError} />
          {result.data.health && (
            <div className="health-strip">
              {(["RUNNING", "STOPPED", "FAULT"] as const).map((status, i) => (
                <div key={status}>
                  <small>{["运行", "停机", "故障"][i]}占比</small>
                  <strong>
                    {result.data!.health!.status_breakdown[status]
                      .duration_ratio === null
                      ? "—"
                      : `${(result.data!.health!.status_breakdown[status].duration_ratio! * 100).toFixed(1)}%`}
                  </strong>
                </div>
              ))}
              <div>
                <small>新故障 / 告警</small>
                <strong>
                  {result.data.health.fault_summary.new_trigger_count} /{" "}
                  {result.data.health.alarm_summary.new_trigger_count}
                </strong>
              </div>
            </div>
          )}
          {series && (
            <>
              <div className="chart-caption">
                <Badge>{series.points.length} 个采样点</Badge>
                {series.downsampled && (
                  <Badge tone="amber">已降采样 · 保留极值与触发点</Badge>
                )}
                {series.markers_truncated && (
                  <Badge tone="amber">事件标记已截断</Badge>
                )}
                <small>北京时间 · 滚轮或拖动缩放</small>
              </div>
              {series.points.length ? (
                <Chart
                  label="遥测时序波形与故障触发线"
                  option={option}
                  height={series.fields.length * 155 + 45}
                />
              ) : (
                <Empty title="窗口内暂无遥测数据">
                  请调整时间窗口或检查设备源。
                </Empty>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

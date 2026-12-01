import type { Health, TelemetrySnapshot } from "../api/types";
import { decodeWord, formatDuration, formatNumber, SIGNAL_GROUPS, SIGNAL_NAMES, SIGNALS, signalValue } from "../lib/telemetrySignals";

export default function MonitorSignalTable({ snapshot, health }: { snapshot?: TelemetrySnapshot; health?: Health }) {
  return <details className="monitor-signals monitor-card"><summary>全量运行参数与控制/状态字明细表 <span>21 项</span></summary>
    <div className="monitor-table-scroll"><table><thead><tr><th>信号</th><th>当前值</th><th>窗口均值</th><th>谷值 / 峰值</th><th>单位</th></tr></thead>
      {SIGNAL_GROUPS.map((group, groupIndex) => <tbody key={group}><tr className="monitor-group"><th colSpan={5}>{group}</th></tr>
        {SIGNAL_NAMES.filter((name) => SIGNALS[name].group === groupIndex).map((name) => {
          const value = snapshot?.signals[name], stats = health?.signal_stats?.[name];
          const current = name === "control_word" || name === "status_word" ? decodeWord(name, value) : name === "system_run_time" ? formatDuration(signalValue(name, value), true) : formatNumber(signalValue(name, value), 2);
          return <tr key={name}><th scope="row">{SIGNALS[name].label}<small>{name}</small></th><td title={name === "system_run_time" && value != null ? `${value} s` : undefined}>{current}</td><td>{formatNumber(stats?.mean, 2)}</td><td>{formatNumber(stats?.min?.value, 2)} / {formatNumber(stats?.max?.value, 2)}</td><td>{(name === "system_run_time" ? "" : SIGNALS[name].unit) || "—"}</td></tr>;
        })}</tbody>)}
    </table></div>
  </details>;
}

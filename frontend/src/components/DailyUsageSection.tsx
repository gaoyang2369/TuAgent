import { useCallback, useState } from "react";
import { adminApi } from "../api/admin";
import { Empty, ErrorNotice, Loading, useAsync } from "./ui";

const usd = new Intl.NumberFormat("zh-CN", {
  style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 6,
});

export function DailyUsageSection({ revision }: { revision: number }) {
  const [day, setDay] = useState(() => new Date().toISOString().slice(0, 10));
  return <section className="table-card daily-usage">
    <div className="section-header">
      <h2>按日用量与费用明细</h2>
      <label>UTC 日期 <input type="date" value={day} onChange={(e) => setDay(e.target.value)} /></label>
    </div>
    {day ? <UsageRows key={`${day}-${revision}`} day={day} /> : <Empty title="请选择 UTC 日期" />}
  </section>;
}

function UsageRows({ day }: { day: string }) {
  const usage = useAsync(useCallback(() => adminApi.usageSummary(day), [day]));
  if (usage.loading) return <Loading text="正在读取当日用量…" />;
  if (usage.error) return <><ErrorNotice error={usage.error} /><button onClick={usage.reload}>重试读取用量</button></>;
  const rows = usage.data?.items ?? [];
  const totals = rows.reduce((sum, row) => ({
    runs: sum.runs + row.runs, tokens: sum.tokens + row.total_tokens,
    cost: sum.cost + Number(row.estimated_cost_usd),
  }), { runs: 0, tokens: 0, cost: 0 });
  return <>
    <dl className="usage-totals tabular-nums">
      <div><dt>总运行数</dt><dd>{totals.runs.toLocaleString("zh-CN")}</dd></div>
      <div><dt>总 Token</dt><dd>{totals.tokens.toLocaleString("zh-CN")}</dd></div>
      <div><dt>总估算费用</dt><dd>{usd.format(totals.cost)}</dd></div>
    </dl>
    {rows.length === 0 ? <Empty title="所选 UTC 日期暂无运行记录" /> :
      <div className="table-scroll"><table className="tabular-nums" aria-label="按日用量与费用明细">
        <thead><tr>{["用户", "模型", "运行次数", "失败 / 错误率", "输入 Token", "输出 Token", "总 Token", "估算费用（USD）"]
          .map((column) => <th key={column}>{column}</th>)}</tr></thead>
        <tbody>{rows.map((row) => <tr key={JSON.stringify([row.user_id, row.model_name])}>
          <td><strong>{row.display_name || row.username || row.user_id}</strong>{row.username && <small>@{row.username}</small>}</td>
          <td>{row.model_name}</td><td>{row.runs}</td>
          <td>{row.failed_runs} / {row.error_rate.toLocaleString("zh-CN", { style: "percent", maximumFractionDigits: 2 })}</td>
          <td>{row.input_tokens.toLocaleString("zh-CN")}</td><td>{row.output_tokens.toLocaleString("zh-CN")}</td>
          <td>{row.total_tokens.toLocaleString("zh-CN")}</td><td>{usd.format(Number(row.estimated_cost_usd))}</td>
        </tr>)}</tbody>
      </table></div>}
  </>;
}

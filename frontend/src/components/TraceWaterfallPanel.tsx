import { useCallback, useState } from "react";
import { sessionTraces, tracesApi } from "../api/traces";
import { Badge, Empty, ErrorNotice, Loading, dateTime, useAsync } from "./ui";
export default function TraceWaterfallPanel({
  sessionId,
  runId,
  revision,
}: {
  sessionId: string;
  runId?: string;
  revision: number;
}) {
  const list = useAsync(
    useCallback(() => {
      void revision;
      return sessionTraces(sessionId);
    }, [sessionId, revision]),
  );
  const [selected, setSelected] = useState("");
  const id = selected || runId || list.data?.[0]?.run_id;
  const result = useAsync(
    useCallback(() => {
      void revision;
      return id ? tracesApi.get(id) : Promise.resolve(null);
    }, [id, revision]),
  );
  const trace = result.data,
    raw = trace?.spans_json,
    span = Array.isArray(raw) ? raw[0] : raw;
  const rows =
    span?.turns?.flatMap((turn) => [
      { ...turn, name: `Turn ${turn.turn}`, tool: false },
      ...turn.tools.map((tool) => ({ ...tool, tool: true })),
    ]) || [];
  return (
    <div className="panel-content">
      <h3>运行链路</h3>
      <select
        aria-label="历史运行 Trace"
        value={id || ""}
        onChange={(e) => setSelected(e.target.value)}
      >
        <option value="">选择运行记录</option>
        {list.data?.map((t) => (
          <option key={t.run_id} value={t.run_id}>
            {dateTime(t.started_at)} · {t.status}
          </option>
        ))}
      </select>
      <ErrorNotice error={list.error || result.error} />
      {result.loading && <Loading />}
      {trace ? (
        <>
          <div className="token-grid">
            {(["input_tokens", "output_tokens", "total_tokens"] as const).map(
              (key, i) => (
                <div key={key}>
                  <small>{["Input", "Output", "Total"][i]} Token</small>
                  <strong>{trace[key].toLocaleString()}</strong>
                </div>
              ),
            )}
          </div>
          <div className="panel-actions">
            <Badge tone={trace.status === "completed" ? "green" : "amber"}>
              {trace.status}
            </Badge>
            <small>
              {trace.duration_ms.toFixed(1)} ms · {trace.model_name}
            </small>
          </div>
          <div className="waterfall-axis">
            <span>0 ms</span>
            <span>{trace.duration_ms.toFixed(0)} ms</span>
          </div>
          <div className="waterfall">
            {rows.map((row, i) => (
              <div
                className={`waterfall-row ${row.tool ? "tool" : ""}`}
                key={i}
              >
                <div>
                  <span title={row.name}>{row.name}</span>
                  <small>
                    {row.duration_ms.toFixed(1)} ms · {row.status}
                  </small>
                </div>
                <div className="waterfall-track">
                  {row.start !== null && span?.start != null ? (
                    <span
                      title={`${row.duration_ms.toFixed(1)} ms`}
                      className={row.error_code ? "failed" : ""}
                      style={{
                        left: `${Math.max(0, (((row.start - span.start) * 1000) / Math.max(trace.duration_ms, 1)) * 100)}%`,
                        width: `${Math.max(0.5, (row.duration_ms / Math.max(trace.duration_ms, 1)) * 100)}%`,
                      }}
                    />
                  ) : (
                    <small>未启动</small>
                  )}
                </div>
              </div>
            ))}
          </div>
          {!rows.length && <Empty title="暂无已结算的跨度数据" />}
        </>
      ) : (
        !result.loading && (
          <Empty title="尚无运行记录">
            完成一次诊断后查看各轮与并发工具耗时。
          </Empty>
        )
      )}
    </div>
  );
}

import type { QuotaStatus } from "../api/types";

export function TokenQuotaMeter({ quota }: { quota: QuotaStatus }) {
  const { daily_token_limit: limit, used_tokens: used } = quota;
  const tone = quota.remaining_tokens === 0 ? "exhausted" : used >= limit * 0.85 ? "warning" : "";
  return <div className="quota-meter tabular-nums">
    <strong>{used.toLocaleString("zh-CN")} / {limit ? limit.toLocaleString("zh-CN") : "不限"}</strong>
    {limit > 0 && <progress className={tone} aria-label="今日 Token 使用进度"
      max={limit} value={Math.min(used, limit)} />}
  </div>;
}

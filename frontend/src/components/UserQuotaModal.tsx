import { useState } from "react";
import { adminApi } from "../api/admin";
import type { ManagedUser, QuotaDefaults, QuotaOverrides } from "../api/types";
import { ErrorNotice, Modal, useAction } from "./ui";

const inherited: QuotaOverrides = {
  daily_token_limit: null, daily_cost_limit_usd: null, max_concurrent_runs: null,
};
const modes = { default: "系统默认", unlimited: "不限额", custom: "自定义" } as const;
type Mode = keyof typeof modes;

function positiveInteger(value: string, max: number, error: string) {
  const number = Number(value);
  if (!/^\d+$/.test(value) || !Number.isSafeInteger(number) || number < 1 || number > max) {
    throw new Error(error);
  }
  return number;
}

export function UserQuotaModal({ user, defaults, onClose, onSaved }: {
  user: ManagedUser; defaults: QuotaDefaults; onClose: () => void; onSaved: () => void;
}) {
  const overrides = user.quota.overrides;
  const limit = overrides.daily_token_limit;
  const [mode, setMode] = useState<Mode>(limit === null ? "default" : limit === 0 ? "unlimited" : "custom");
  const [tokens, setTokens] = useState(limit ? String(limit) : "");
  const [cost, setCost] = useState(String(overrides.daily_cost_limit_usd ?? ""));
  const [concurrent, setConcurrent] = useState(String(overrides.max_concurrent_runs ?? ""));
  const action = useAction();

  function save(reset = false) {
    if (action.busy) return;
    void action.run(async () => {
      const patch = { ...inherited };
      if (!reset) {
        if (mode === "unlimited") patch.daily_token_limit = 0;
        if (mode === "custom") patch.daily_token_limit = positiveInteger(tokens, Number.MAX_SAFE_INTEGER,
          "请输入可精确表示的 Token 正整数（最多 9,007,199,254,740,991）。");
        if (cost !== "") {
          if (!/^(?:\d+(?:\.\d{1,4})?|\.\d{1,4})$/.test(cost) || Number(cost) >= 1000000)
            throw new Error("费用上限须在 0 至 999999.9999 USD 之间，最多四位小数。");
          patch.daily_cost_limit_usd = cost;
        }
        if (concurrent !== "") patch.max_concurrent_runs = positiveInteger(concurrent, 255, "并发数须为 1 至 255 的整数。");
      }
      await adminApi.updateUserQuota(user.id, patch);
      onSaved();
    });
  }

  return <Modal title={`为 ${user.username} 配置配额`} onClose={() => { if (!action.busy) onClose(); }}>
    <form className="quota-form" onSubmit={(event) => { event.preventDefault(); save(); }}>
      <fieldset disabled={action.busy}>
        <legend>每日 Token 上限</legend>
        <div className="quota-modes">{(Object.keys(modes) as Mode[]).map((value) =>
          <label key={value}><input type="radio" name="token-mode" checked={mode === value}
            onChange={() => setMode(value)} />{modes[value]}</label>)}</div>
        {mode === "default" && <small>系统默认 · {defaults.daily_token_limit === 0 ? "不限额" : `${defaults.daily_token_limit.toLocaleString("zh-CN")} Token`}</small>}
        {mode === "custom" && <>
          <input aria-label="自定义 Token 上限" inputMode="numeric" value={tokens} onChange={(e) => setTokens(e.target.value)} />
          <div className="quota-presets">{[50, 200, 500].map((n) =>
            <button type="button" key={n} onClick={() => setTokens(String(n * 10000))}>{n} 万</button>)}</div>
        </>}
      </fieldset>
      <label>每日费用上限（USD）
        <input inputMode="decimal" value={cost} disabled={action.busy} onChange={(e) => setCost(e.target.value)}
          placeholder={`系统默认 · ${defaults.daily_cost_limit_usd} USD`} />
        <small>0 关闭费用限额，留空使用系统默认。</small>
      </label>
      <label>最大并发运行数
        <input inputMode="numeric" value={concurrent} disabled={action.busy} onChange={(e) => setConcurrent(e.target.value)}
          placeholder={`系统默认 · ${defaults.max_concurrent_runs}`} />
        <small>1 至 255，留空使用系统默认。</small>
      </label>
      <ErrorNotice error={action.error} />
      <div className="quota-actions">
        <button type="button" disabled={action.busy} onClick={() => save(true)}>恢复系统默认</button>
        <button className="primary" type="submit" disabled={action.busy}>{action.busy ? "正在保存…" : "保存配额"}</button>
      </div>
    </form>
  </Modal>;
}

import { useState } from "react";
import type {
  Session,
  SessionChanges,
  Source,
  WindowMode,
  Scope,
} from "../api/types";
export const toBeijingInput = (ms: number | null) =>
  ms == null ? "" : new Date(ms + 8 * 3600000).toISOString().slice(0, 16);
export default function SessionContext({
  session,
  sources,
  disabled,
  onChange,
}: {
  session: Session;
  sources: Source[];
  disabled: boolean;
  onChange: (data: SessionChanges) => void;
}) {
  const [start, setStart] = useState(toBeijingInput(session.default_start_ms)),
    [end, setEnd] = useState(toBeijingInput(session.default_end_ms)),
    [rangeError, setRangeError] = useState("");
  function range(a: string, b: string) {
    setStart(a);
    setEnd(b);
    if (!a || !b) return;
    const from = Date.parse(a + "+08:00"),
      to = Date.parse(b + "+08:00");
    if (!Number.isFinite(from) || to <= from || to - from > 604800000) {
      setRangeError("结束时间须晚于开始时间，跨度不超过七天");
      return;
    }
    setRangeError("");
    onChange({
      default_window_mode: "range",
      default_start_ms: from,
      default_end_ms: to,
    });
  }
  function mode(mode: WindowMode) {
    if (mode === "range") {
      const end = Date.now(),
        start = end - 3600000;
      setStart(toBeijingInput(start));
      setEnd(toBeijingInput(end));
      onChange({
        default_window_mode: mode,
        default_start_ms: start,
        default_end_ms: end,
      });
    } else
      onChange({
        default_window_mode: mode,
        ...(mode === "last_seconds" ? { default_last_seconds: 3600 } : {}),
      });
  }
  return (
    <fieldset disabled={disabled} className="context-fields">
      <legend>诊断上下文</legend>
      <label>
        设备数据源
        <select
          value={session.default_source || ""}
          onChange={(e) => onChange({ default_source: e.target.value || null })}
        >
          <option value="">由问题指定设备</option>
          {sources.map((s) => (
            <option key={s.table_name} value={s.table_name}>
              {s.description} · {s.table_name}
            </option>
          ))}
        </select>
      </label>
      <label>
        时间窗口
        <select
          value={session.default_window_mode}
          onChange={(e) => mode(e.target.value as WindowMode)}
        >
          <option value="last_seconds">相对时间</option>
          <option value="range">固定起止时间</option>
          <option value="none">不限定时间</option>
        </select>
      </label>
      {session.default_window_mode === "last_seconds" && (
        <>
          <div className="time-presets">
            {[
              [300, "5 分钟"],
              [3600, "1 小时"],
              [21600, "6 小时"],
              [86400, "24 小时"],
            ].map(([seconds, text]) => (
              <button
                type="button"
                className={
                  session.default_last_seconds === seconds ? "selected" : ""
                }
                key={seconds}
                onClick={() =>
                  onChange({ default_last_seconds: Number(seconds) })
                }
              >
                {text}
              </button>
            ))}
          </div>
          <label>
            自定义秒数
            <input
              key={session.default_last_seconds}
              type="number"
                required
              min={1}
              max={604800}
              defaultValue={session.default_last_seconds || 3600}
              onBlur={(e) => {
                if (e.target.reportValidity())
                  onChange({ default_last_seconds: Number(e.target.value) });
              }}
            />
          </label>
        </>
      )}
      {session.default_window_mode === "range" && (
        <>
          <label>
            开始（北京时间）
            <input
              type="datetime-local"
              value={start}
              onChange={(e) => range(e.target.value, end)}
            />
          </label>
          <label>
            结束（北京时间）
            <input
              type="datetime-local"
              value={end}
              onChange={(e) => range(start, e.target.value)}
            />
          </label>
          {rangeError && (
            <small role="alert" className="red-text">
              {rangeError}
            </small>
          )}
        </>
      )}
      <label>
        手册检索范围
        <select
          value={session.manual_scope}
          onChange={(e) => onChange({ manual_scope: e.target.value as Scope })}
        >
          <option value="all">全部可见手册</option>
          <option value="global">全局手册</option>
          <option value="private">我的私有手册</option>
        </select>
      </label>
      <p className="context-note">
        参数自动保存 · 遥测数据只读
        <br />
        固定窗口采用北京时间
      </p>
    </fieldset>
  );
}

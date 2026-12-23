import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import MonitorPage from "../../pages/MonitorPage";
import { useAuth } from "../../store/auth";
import { accessFor, tokens } from "../../test/fixtures";
import WorkspacePage from "../../pages/WorkspacePage";
import { AppNavigation } from "../AppLayout";
import { TelemetryOverviewProvider } from "../../lib/telemetryOverview";
import { telemetryApi } from "../../api/telemetry";
import { sessionsApi } from "../../api/sessions";
import { streamRun } from "../../api/sse";
import type { Session, HistoryPage, TelemetryEvents, TelemetryOverview } from "../../api/types";
import type { ChartClick } from "../Chart";
import { MONITOR_DEVICES } from "../../lib/telemetrySignals";
import { monitorEvents, monitorHealth, monitorNow, monitorOverview, monitorSeries } from "../../test/monitorFixtures";
vi.mock("../Chart", () => ({ default: ({ onDataZoom, onChartClick, zoomRange }: { onDataZoom?: () => void; onChartClick?: (event: ChartClick) => void; zoomRange?: unknown }) => <div data-testid="chart" data-zoom={JSON.stringify(zoomRange)}><button onClick={onDataZoom}>缩放图表</button><button onClick={() => onChartClick?.({ seriesType: "bar", dataIndex: 7 })}>事件柱</button></div> }));
vi.mock("../../api/sse", () => ({ streamRun: vi.fn() }));
vi.mock("../CitationPreview", () => ({ default: () => null }));
const session = { id: "monitor-session", title: "3# 变频电机 · F30002", default_source: MONITOR_DEVICES[2], default_window_mode: "none", default_last_seconds: null, default_start_ms: null, default_end_ms: null, manual_scope: "all", messages: [], older_cursor: null, latest_cursor: null, replaced: false, total_tokens: 0, message_count: 0 } as unknown as HistoryPage;
function RouteState() { const location = useLocation(); return <output data-testid="route-state">{JSON.stringify(location.state)}</output>; }
async function mount(path = `/monitor?device=${MONITOR_DEVICES[2]}&window=1h`) {
  render(<MemoryRouter initialEntries={[path]}><TelemetryOverviewProvider><AppNavigation /><Routes><Route path="/monitor" element={<MonitorPage />} /><Route path="/workspace" element={<WorkspacePage />} /><Route path="/reports" element={<p>报告页</p>} /></Routes><RouteState /></TelemetryOverviewProvider></MemoryRouter>);
  await act(async () => {});
}
const tick = async (ms: number) => {
  // Flush React between completion-driven timer cycles, as the browser does.
  while (ms > 0) { const step = Math.min(ms, 1000); await act(async () => { await vi.advanceTimersByTimeAsync(step); }); ms -= step; }
};
beforeEach(() => {
  useAuth.getState().setTokens(tokens);
  vi.useFakeTimers(); vi.setSystemTime(monitorNow);
  Object.defineProperty(document, "visibilityState", { configurable: true, value: "visible" });
  vi.spyOn(telemetryApi, "overview").mockResolvedValue(monitorOverview());
  vi.spyOn(telemetryApi, "health").mockResolvedValue(monitorHealth());
  vi.spyOn(telemetryApi, "series").mockResolvedValue(monitorSeries());
  vi.spyOn(telemetryApi, "events").mockResolvedValue(monitorEvents());
  vi.spyOn(telemetryApi, "sources").mockResolvedValue({ items: [] });
  vi.spyOn(sessionsApi, "list").mockResolvedValue({ items: [session], total: 1, page: 1, page_size: 20 });
  vi.spyOn(sessionsApi, "history").mockResolvedValue(session);
  vi.spyOn(sessionsApi, "create").mockResolvedValue(session);
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.clearAllMocks(); });

it("shows only the empty trigger label when neither summary has a confirmed trigger", async () => {
  const health = monitorHealth();
  health.fault_summary.latest_confirmed_trigger = null;
  health.alarm_summary.latest_confirmed_trigger = null;
  vi.mocked(telemetryApi.health).mockResolvedValue(health);
  await mount();
  expect(screen.getByText("暂无确认触发", { exact: true })).toBeVisible();
});
it("shares the monitor's 5s overview with navigation and polls short data every 6s", async () => {
  await mount();
  expect(telemetryApi.overview).toHaveBeenCalledTimes(1);
  expect(screen.getByLabelText("设备有活跃故障")).toHaveClass("fault");
  expect(screen.getByRole("button", { name: "暂停实时" })).toBeInTheDocument();
  await tick(5000); expect(telemetryApi.overview).toHaveBeenCalledTimes(2); expect(telemetryApi.series).toHaveBeenCalledTimes(1);
  await tick(1000); expect(telemetryApi.series).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", { name: "关闭新事件通知" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("link", { name: "诊断报告库" })); await act(async () => {});
  const count = vi.mocked(telemetryApi.overview).mock.calls.length;
  await tick(14999); expect(telemetryApi.overview).toHaveBeenCalledTimes(count);
  await tick(1); expect(telemetryApi.overview).toHaveBeenCalledTimes(count + 1);
});
it("prefers the red fault badge, falls back to amber alarms and hides badges on failure", async () => {
  const alarm = monitorOverview(); alarm.items.forEach((item) => { item.active_fault = null; });
  vi.mocked(telemetryApi.overview).mockResolvedValue(alarm);
  await mount("/reports"); expect(screen.getByLabelText("设备有活跃报警")).toHaveClass("warn");
  vi.mocked(telemetryApi.overview).mockRejectedValue(new Error("offline"));
  await tick(15000); expect(screen.queryByLabelText("设备有活跃报警")).not.toBeInTheDocument();
});
it("pauses long windows, avoids seven-day event/series reads and drills only on demand", async () => {
  await mount(`/monitor?device=${MONITOR_DEVICES[2]}&window=7d`);
  expect(telemetryApi.events).not.toHaveBeenCalled(); expect(telemetryApi.series).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "恢复实时" })).toHaveTextContent("历史浏览");
  await tick(12000); expect(telemetryApi.health).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "事件柱" })); await act(async () => {});
  const bucket = monitorHealth().event_buckets![7];
  expect(telemetryApi.events).toHaveBeenLastCalledWith(MONITOR_DEVICES[2], { start_ms: bucket.start_ms, end_ms: bucket.start_ms + 300_000 }, "all", expect.any(AbortSignal));
  expect(screen.getByRole("button", { name: "返回 7d 总览" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回 7d 总览" })); await act(async () => {});
  expect(telemetryApi.events).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "恢复实时" })); await act(async () => {});
  expect(screen.getByRole("button", { name: "1h" })).toHaveAttribute("aria-pressed", "true");
});
it("pauses manual zoom and event focus, then resets zoom and refreshes immediately", async () => {
  vi.mocked(telemetryApi.series).mockResolvedValue({ ...monitorSeries(), downsampled: false });
  await mount();
  fireEvent.click(screen.getByRole("button", { name: "缩放图表" }));
  await tick(12000); expect(telemetryApi.series).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getAllByRole("button", { name: "定位波形" })[0]);
  expect(screen.getByTestId("chart").dataset.zoom).toContain('"start_ms"');
  const event = monitorEvents().events[0];
  expect(JSON.parse(screen.getByTestId("chart").dataset.zoom!)).toEqual({ start_ms: event.trigger!.timestamp_ms - 120000, end_ms: monitorNow });
  fireEvent.click(screen.getByRole("button", { name: "恢复实时" })); await act(async () => {});
  expect(screen.getByTestId("chart").dataset.zoom).toBe("null");
  expect(telemetryApi.series).toHaveBeenCalledTimes(2);
});
it("aborts hidden requests and resumes only the previous live mode", async () => {
  await mount();
  const signal = vi.mocked(telemetryApi.series).mock.calls[0][3]!;
  Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
  fireEvent(document, new Event("visibilitychange")); await tick(12000);
  expect(signal.aborted).toBe(true); expect(telemetryApi.series).toHaveBeenCalledTimes(1); expect(telemetryApi.overview).toHaveBeenCalledTimes(1);
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
  fireEvent(document, new Event("visibilitychange")); await act(async () => {});
  expect(telemetryApi.series).toHaveBeenCalledTimes(2);
  fireEvent.click(screen.getByRole("button", { name: "暂停实时" }));
  Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true }); fireEvent(document, new Event("visibilitychange"));
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true }); fireEvent(document, new Event("visibilitychange"));
  await tick(12000); expect(telemetryApi.series).toHaveBeenCalledTimes(2);
});
it("stops after three consecutive data errors until an explicit reconnect", async () => {
  await mount(); vi.mocked(telemetryApi.health).mockRejectedValue(new Error("offline"));
  await tick(18000); expect(screen.getByRole("alert")).toHaveTextContent("连续读取失败");
  const count = vi.mocked(telemetryApi.health).mock.calls.length;
  await tick(18000); expect(telemetryApi.health).toHaveBeenCalledTimes(count);
  vi.mocked(telemetryApi.health).mockResolvedValue(monitorHealth());
  fireEvent.click(screen.getByRole("button", { name: "重新连接" })); await act(async () => {});
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  await tick(6000); expect(telemetryApi.health).toHaveBeenCalledTimes(count + 2);
});
it("backs off overview errors too and restores both streams", async () => {
  await mount(); vi.mocked(telemetryApi.overview).mockRejectedValue(new Error("offline"));
  await tick(15000); const count = vi.mocked(telemetryApi.overview).mock.calls.length, reads = vi.mocked(telemetryApi.series).mock.calls.length;
  await tick(15000); expect(telemetryApi.overview).toHaveBeenCalledTimes(count); expect(telemetryApi.series).toHaveBeenCalledTimes(reads);
  vi.mocked(telemetryApi.overview).mockResolvedValue(monitorOverview());
  fireEvent.click(screen.getByRole("button", { name: "重新连接" })); await act(async () => {});
  expect(screen.getByRole("button", { name: "暂停实时" })).toBeInTheDocument();
});
it("announces only new live triggers and does not reannounce a dismissed fingerprint", async () => {
  await mount();
  const response = monitorEvents(); const event = { ...response.events[0], ref: "new", code: "F99999", trigger: { ...response.events[0].trigger!, timestamp_ms: monitorNow } };
  vi.mocked(telemetryApi.events).mockResolvedValue({ ...response, events: [event, ...response.events] });
  await tick(6000); expect(screen.getByRole("button", { name: "关闭新事件通知" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "关闭新事件通知" }));
  await tick(6000); expect(screen.queryByRole("button", { name: "关闭新事件通知" })).not.toBeInTheDocument();
});
it("ignores late aborted responses on device changes and validates URL fallback", async () => {
  let resolve!: (data: TelemetryEvents) => void;
  vi.mocked(telemetryApi.events).mockReturnValueOnce(new Promise((done) => { resolve = done; }));
  await mount("/monitor?device=invalid&window=invalid");
  expect(screen.getByRole("button", { name: "选择 1# 变频电机" })).toHaveAttribute("aria-pressed", "true");
  const signal = vi.mocked(telemetryApi.events).mock.calls[0][3]!;
  fireEvent.click(screen.getByRole("button", { name: "选择 2# 变频电机" })); await act(async () => {});
  expect(signal.aborted).toBe(true);
  await act(async () => resolve({ ...monitorEvents(), events: [{ ...monitorEvents().events[0], code: "F11111" }] }));
  expect(screen.queryByText("F11111")).not.toBeInTheDocument();
});
it("creates one session, prefills and focuses the composer, clears route state and never sends", async () => {
  let resolve!: (value: Session) => void;
  vi.mocked(sessionsApi.create).mockReturnValue(new Promise((done) => { resolve = done; }));
  await mount();
  const buttons = screen.getAllByRole("button", { name: "AI 诊断" });
  fireEvent.click(buttons[1]); fireEvent.click(buttons[1]); expect(sessionsApi.create).toHaveBeenCalledTimes(1);
  await act(async () => resolve(session));
  const input = screen.getByRole("textbox", { name: "诊断问题" });
  expect((input as HTMLTextAreaElement).value).toContain("3# 变频电机");
  expect((input as HTMLTextAreaElement).value).toContain("F30002");
  expect(input).toHaveFocus(); expect(screen.getByTestId("route-state")).toHaveTextContent("null");
  expect(streamRun).not.toHaveBeenCalled();
  expect(screen.getByRole("link", { name: "查看实时数据" })).toHaveAttribute("href", `/monitor?device=${MONITOR_DEVICES[2]}`);
});
it("ignores late overview results from the previous route after cancellation", async () => {
  let resolve!: (value: TelemetryOverview) => void;
  vi.mocked(telemetryApi.overview).mockReturnValueOnce(new Promise((done) => { resolve = done; }));
  await mount(); const signal = vi.mocked(telemetryApi.overview).mock.calls[0][0]!;
  fireEvent.click(screen.getByRole("link", { name: "诊断报告库" })); await act(async () => {});
  expect(signal.aborted).toBe(true);
  const empty = monitorOverview(); empty.items = [];
  await act(async () => resolve(empty)); expect(screen.getByLabelText("设备有活跃故障")).toBeInTheDocument();
});
it("lets slow overview and waveform reads finish before scheduling the next cycle", async () => {
  let resolveOverview!: (value: TelemetryOverview) => void, resolveSeries!: (value: ReturnType<typeof monitorSeries>) => void;
  vi.mocked(telemetryApi.overview).mockReturnValueOnce(new Promise((resolve) => { resolveOverview = resolve; }));
  vi.mocked(telemetryApi.series).mockReturnValueOnce(new Promise((resolve) => { resolveSeries = resolve; }));
  await mount();
  const overviewSignal = vi.mocked(telemetryApi.overview).mock.calls[0][0]!;
  const seriesSignal = vi.mocked(telemetryApi.series).mock.calls[0][3]!;
  await tick(20000);
  expect(overviewSignal.aborted).toBe(false); expect(seriesSignal.aborted).toBe(false);
  expect(telemetryApi.overview).toHaveBeenCalledTimes(1); expect(telemetryApi.series).toHaveBeenCalledTimes(1);
  await act(async () => { resolveOverview(monitorOverview()); resolveSeries(monitorSeries()); });
  expect(screen.getByTestId("chart")).toBeInTheDocument();
  await tick(4999); expect(telemetryApi.overview).toHaveBeenCalledTimes(1);
  await tick(1); expect(telemetryApi.overview).toHaveBeenCalledTimes(2);
  await tick(1000); expect(telemetryApi.series).toHaveBeenCalledTimes(2);
});
it("keeps the chart and summary while presets replace only series, including in-flight reads", async () => {
  await mount(); const chart = screen.getByTestId("chart");
  let resolve!: (value: ReturnType<typeof monitorSeries>) => void;
  vi.mocked(telemetryApi.series).mockReturnValueOnce(new Promise((done) => { resolve = done; }));
  fireEvent.click(screen.getByRole("button", { name: "热态负载" })); await act(async () => {});
  expect(screen.getByTestId("chart")).toBe(chart);
  expect(telemetryApi.health).toHaveBeenCalledTimes(1); expect(telemetryApi.events).toHaveBeenCalledTimes(1);
  const signal = vi.mocked(telemetryApi.series).mock.calls[1][3]!;
  fireEvent.click(screen.getByRole("button", { name: "速度转矩" })); await act(async () => {});
  expect(signal.aborted).toBe(true);
  await act(async () => resolve(monitorSeries()));
  expect(telemetryApi.health).toHaveBeenCalledTimes(1); expect(telemetryApi.events).toHaveBeenCalledTimes(1);
  expect(screen.getByTestId("chart")).toBe(chart);
});
it("drills downsampled event focus into its padded range with 2000-point capacity", async () => {
  await mount();
  const event = monitorEvents().events[0];
  fireEvent.click(screen.getAllByRole("button", { name: "定位波形" })[0]); await act(async () => {});
  expect(telemetryApi.series).toHaveBeenLastCalledWith(MONITOR_DEVICES[2], expect.any(Array), { start_ms: event.trigger!.timestamp_ms - 120000, end_ms: event.last_observed.timestamp_ms + 120000 }, expect.any(AbortSignal), 2000);
  expect(screen.getByRole("button", { name: "返回 1h 总览" })).toBeInTheDocument();
  await tick(12000); expect(telemetryApi.series).toHaveBeenCalledTimes(2);
  fireEvent.click(screen.getByRole("button", { name: "返回 1h 总览" })); await act(async () => {});
  expect(vi.mocked(telemetryApi.series).mock.calls.at(-1)?.[4]).toBe(500);
});

it("keeps guest telemetry visible and hides every AI diagnosis action", async () => {
  useAuth.getState().setUser({ ...tokens.user, role: "guest", ...accessFor("guest") });
  await mount();
  expect(screen.getByRole("heading", { name: "实时监控" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "AI 诊断" })).not.toBeInTheDocument();
  expect(telemetryApi.series).toHaveBeenCalled();
});

it("resolves a foreign device deep link to the assigned device before reads", async () => {
  useAuth.getState().setUser({ ...tokens.user, ...accessFor("engineer", [MONITOR_DEVICES[1]]) });
  await mount();
  expect(screen.getAllByRole("button", { name: /选择 .*变频电机/ })).toHaveLength(1);
  expect(vi.mocked(telemetryApi.series).mock.calls.every(([name]) => name === MONITOR_DEVICES[1])).toBe(true);
  expect(telemetryApi.series).toHaveBeenCalled();
});

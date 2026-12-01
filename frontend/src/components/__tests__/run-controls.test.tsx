import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import WorkspacePage from "../../pages/WorkspacePage";
import { sessionsApi } from "../../api/sessions";
import { diagnosesApi } from "../../api/diagnoses";
import { telemetryApi } from "../../api/telemetry";
import { streamRun } from "../../api/sse";
import type { SessionDetail } from "../../api/types";
import type { RunEvent } from "../../api/sse";
import { diagnosis, message } from "../../test/fixtures";
vi.mock("../../api/sse", () => ({ streamRun: vi.fn() }));
vi.mock("../TelemetryChartPanel", () => ({ default: () => null }));
vi.mock("../CitationPreview", () => ({ default: () => null }));
vi.mock("../TraceWaterfallPanel", () => ({ default: () => null }));
const session: SessionDetail = {
  id: "s",
  title: "测试会话",
  default_source: null,
  default_window_mode: "none",
  default_last_seconds: null,
  default_start_ms: null,
  default_end_ms: null,
  manual_scope: "all",
  model_name: null,
  message_count: 0,
  total_tokens: 0,
  last_message_at: null,
  created_at: "",
  updated_at: "",
  messages: [],
  diagnosis_records: [],
};
beforeEach(() => {
  vi.spyOn(sessionsApi, "list").mockResolvedValue({
    items: [session],
    page: 1,
    page_size: 20,
    total: 1,
  });
  vi.spyOn(sessionsApi, "get").mockResolvedValue(session);
  vi.spyOn(telemetryApi, "sources").mockResolvedValue({ items: [] });
  Element.prototype.scrollIntoView = vi.fn();
});
async function send() {
  render(
    <MemoryRouter initialEntries={["/workspace?session=s"]}>
      <WorkspacePage />
    </MemoryRouter>,
  );
  await screen.findByRole("textbox", { name: "诊断问题" });
  fireEvent.change(screen.getByRole("textbox", { name: "诊断问题" }), {
    target: { value: "分析故障" },
  });
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
}
describe("run controls", () => {
  it("starts empty with the inspector closed, respects manual collapse, then opens for a new archive", async () => {
    let emit!: (event: RunEvent) => void;
    let settle!: () => void;
    vi.spyOn(diagnosesApi, "get").mockResolvedValue(diagnosis);
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback) => {
      emit = callback;
      await new Promise<void>((resolve) => { settle = resolve; });
    });
    render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
    expect(await screen.findByRole("button", { name: "展开证据面板" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "诊断问题" }), { target: { value: "健康情况" } });
    fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
    expect(await screen.findByRole("tab", { name: "分析" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "折叠证据面板" }));
    act(() => emit({ event: "assistant_tool_calls", data: { run_id: "r", turn: 1, tool_calls: [
      { id: "h", name: "summarize_device_health", arguments: '{"table_name":"sim_normal"}' },
    ] } }));
    expect(screen.getByRole("button", { name: "展开证据面板" })).toHaveAttribute("aria-expanded", "false");
    act(() => emit({ event: "diagnosis_record", data: { run_id: "r", record_id: diagnosis.id, record: diagnosis.record_json } }));
    expect(screen.getByRole("button", { name: "折叠证据面板" })).toHaveAttribute("aria-expanded", "true");
    await act(async () => {
      emit({ event: "run_end", data: { run_id: "r", status: "completed", can_continue: false,
        error_code: null, duration_ms: 30, usage: null } });
      settle();
    });
  });
  it("opens history automatically and resets a manual view preference when switching sessions", async () => {
    const history = { ...session, id: "history", title: "历史会话", messages: [message({ content: "已检查设备" })] };
    vi.mocked(sessionsApi.list).mockResolvedValue({ items: [session, history], page: 1, page_size: 20, total: 2 });
    vi.mocked(sessionsApi.get).mockImplementation(async (id) => id === "history" ? history : session);
    render(<MemoryRouter initialEntries={["/workspace?session=history"]}><WorkspacePage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "折叠证据面板" }));
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: /测试会话 0 条消息/ }));
    expect(await screen.findByRole("button", { name: "展开证据面板" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: /历史会话 0 条消息/ }));
    expect(await screen.findByRole("button", { name: "折叠证据面板" })).toBeInTheDocument();
  });
  it("calls abort with the SSE run id, waits for settlement, and continues only when allowed", async () => {
    let settle!: () => void;
    vi.mocked(streamRun)
      .mockImplementationOnce(async (_id, _prompt, callback) => {
        callback({
          event: "run_start",
          data: { run_id: "active-run", session_id: "s", started_at: "" },
        });
        await new Promise<void>((resolve) => {
          settle = () => {
            callback({
              event: "run_end",
              data: {
                run_id: "active-run",
                status: "cancelled",
                can_continue: true,
                error_code: null,
                duration_ms: 30,
                usage: null,
              },
            });
            resolve();
          };
        });
      })
      .mockImplementationOnce(async (_id, _prompt, callback) => {
        callback({
          event: "run_end",
          data: {
            run_id: "next-run",
            status: "completed",
            can_continue: false,
            error_code: null,
            duration_ms: 30,
            usage: null,
          },
        });
      });
    const abort = vi
      .spyOn(sessionsApi, "abort")
      .mockResolvedValue({ status: "aborting" });
    await send();
    const stop = await screen.findByRole("button", { name: "停止生成" });
    fireEvent.click(stop);
    await waitFor(() => expect(abort).toHaveBeenCalledWith("active-run"));
    expect(
      screen.queryByRole("button", { name: "继续生成" }),
    ).not.toBeInTheDocument();
    await act(async () => settle());
    fireEvent.click(await screen.findByRole("button", { name: "继续生成" }));
    await waitFor(() => expect(streamRun).toHaveBeenCalledTimes(2));
    expect(vi.mocked(streamRun).mock.calls[1][1]).toBeNull();
    await waitFor(() =>
      expect(
        screen.queryByRole("button", { name: "继续生成" }),
      ).not.toBeInTheDocument(),
    );
  });
  it("shows a recoverable error for premature EOF and unlocks the input", async () => {
    vi.mocked(streamRun).mockImplementationOnce(
      async (_id, _prompt, callback) => {
        callback({
          event: "run_start",
          data: { run_id: "active-run", session_id: "s", started_at: "" },
        });
      },
    );
    await send();
    expect(await screen.findByRole("alert")).toHaveTextContent("连接已断开");
    expect(screen.getByRole("textbox", { name: "诊断问题" })).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "刷新会话结算状态" }),
    ).toBeInTheDocument();
  });
});

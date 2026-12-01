import {
  act,
  within,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import WorkspacePage from "../../pages/WorkspacePage";
import { sessionsApi } from "../../api/sessions";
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
  it("offers copy/export only for final assistant answers, not user messages or tool narration", async () => {
    vi.mocked(sessionsApi.get).mockResolvedValue({ ...session, messages: [
      message({ id: 1, role: "user", content: "生成报告" }),
      message({ id: 2, content: "内部查询过程", tool_calls_json: [{ id: "h", name: "summarize_device_health", arguments: "{}" }] }),
      message({ id: 3, role: "tool_result", tool_call_id: "h", content: "{}" }),
      message({ id: 4, content: "# 最终报告\n\n数据已核对。" }),
    ] });
    render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
    const copy = await screen.findByRole("button", { name: "复制回答" });
    expect(copy.closest("article")).toHaveClass("assistant");
    expect(screen.getAllByRole("button", { name: "导出 Markdown" })).toHaveLength(1);
    expect(document.querySelector(".message.user .answer-actions")).toBeNull();
    expect(document.querySelector(".chat-messages")).not.toHaveTextContent("内部查询过程");
  });
  it("starts closed and respects manual collapse through tools, plans and archive events", async () => {
    let emit!: (event: RunEvent) => void;
    let settle!: () => void;
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback) => {
      emit = callback;
      await new Promise<void>((resolve) => { settle = resolve; });
    });
    render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
    expect(await screen.findByRole("button", { name: "展开分析规划" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "诊断问题" }), { target: { value: "健康情况" } });
    fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
    expect(await screen.findByRole("complementary", { name: "分析规划" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "折叠分析规划" }));
    act(() => emit({ event: "assistant_tool_calls", data: { run_id: "r", turn: 1, tool_calls: [
      { id: "h", name: "summarize_device_health", arguments: '{"table_name":"sim_normal"}' },
    ] } }));
    expect(screen.getByRole("button", { name: "展开分析规划" })).toHaveAttribute("aria-expanded", "false");
    act(() => emit({ event: "diagnosis_record", data: { run_id: "r", record_id: diagnosis.id, record: diagnosis.record_json } }));
    expect(screen.getByRole("button", { name: "展开分析规划" })).toHaveAttribute("aria-expanded", "false");
    await act(async () => {
      emit({ event: "run_end", data: { run_id: "r", status: "completed", can_continue: false,
        error_code: null, duration_ms: 30, usage: null } });
      settle();
    });
  });
  it("keeps history closed and resets manual view preference when switching sessions", async () => {
    const history = { ...session, id: "history", title: "历史会话", messages: [message({ content: "已检查设备" })] };
    vi.mocked(sessionsApi.list).mockResolvedValue({ items: [session, history], page: 1, page_size: 20, total: 2 });
    vi.mocked(sessionsApi.get).mockImplementation(async (id) => id === "history" ? history : session);
    render(<MemoryRouter initialEntries={["/workspace?session=history"]}><WorkspacePage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "展开分析规划" }));
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: /测试会话 0 条消息/ }));
    expect(await screen.findByRole("button", { name: "展开分析规划" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: /历史会话 0 条消息/ }));
    expect(await screen.findByRole("button", { name: "展开分析规划" })).toBeInTheDocument();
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

const endEvent: RunEvent = { event: "run_end", data: { run_id: "r", status: "completed", can_continue: false,
  error_code: null, duration_ms: 1200, usage: null } };
const planEvent: RunEvent = { event: "plan_update", data: { run_id: "r", turn: 1, goal: "检查 3# 变频电机",
  steps: [{ id: "health", title: "汇总运行状态", status: "in_progress", detail: "已定位统计窗口" }] } };
async function pendingRun() {
  let emit!: (event: RunEvent) => void;
  let settle!: () => void;
  vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback) => {
    emit = callback;
    callback({ event: "run_start", data: { run_id: "r", session_id: "s", started_at: "" } });
    await new Promise<void>((resolve) => { settle = resolve; });
  });
  await send();
  return { emit: (event: RunEvent) => act(() => emit(event)), settle: () => act(async () => settle()) };
}
it("moves all text of tool turns out of the main conversation and displays structured plan updates", async () => {
  const run = await pendingRun();
  run.emit({ event: "text_delta", data: { run_id: "r", turn: 1, delta: "我先查询 sim_normal" } });
  const chat = document.querySelector(".chat-messages") as HTMLElement;
  expect(chat).toHaveTextContent("我先查询 1# 变频电机");
  run.emit({ event: "assistant_tool_calls", data: { run_id: "r", turn: 1,
    tool_calls: [{ id: "h", name: "summarize_device_health", arguments: "{}" }] } });
  run.emit({ event: "text_delta", data: { run_id: "r", turn: 1, delta: "，稍后重试。" } });
  expect(chat).not.toHaveTextContent("我先查询");
  expect(chat.querySelector(".tool-timeline")).toBeNull();
  run.emit(planEvent);
  const panel = screen.getByRole("complementary", { name: "分析规划" });
  expect(panel).toHaveTextContent("已定位统计窗口");
  fireEvent.click(within(panel).getByText(/工具记录/));
  expect(panel).toHaveTextContent("我先查询 1# 变频电机，稍后重试。");
  run.emit({ event: "text_delta", data: { run_id: "r", turn: 2, delta: "最终结论：运行平稳。" } });
  expect(chat).toHaveTextContent("最终结论：运行平稳。");
  expect(within(chat).getAllByRole("button", { name: "查看分析过程" })).toHaveLength(1);
  expect(screen.queryByRole("tab")).not.toBeInTheDocument();
  run.emit(endEvent);
  await run.settle();
});
it.each([false, true])("closes exactly 1000ms after run_end unless manually pinned (%s)", async (pinned) => {
  const run = await pendingRun();
  run.emit(planEvent);
  if (pinned) {
    fireEvent.click(screen.getByRole("button", { name: "折叠分析规划" }));
    fireEvent.click(screen.getByRole("button", { name: "展开分析规划" }));
  }
  vi.useFakeTimers();
  try {
    run.emit(endEvent);
    act(() => vi.advanceTimersByTime(999));
    expect(screen.getByRole("complementary", { name: "分析规划" })).toBeInTheDocument();
    act(() => vi.advanceTimersByTime(1));
    expect(!!screen.queryByRole("complementary", { name: "分析规划" })).toBe(pinned);
    await run.settle();
  } finally { vi.useRealTimers(); }
});
it("opens the selected historical run without fetching traces, telemetry or archives", async () => {
  const messages = [message({ id: 1, seq_no: 1, run_id: "a", role: "user", content: "第一问" }),
    message({ id: 2, seq_no: 2, run_id: "a", content: "第一答" }),
    message({ id: 3, seq_no: 3, run_id: "b", role: "user", content: "第二问" }),
    message({ id: 4, seq_no: 4, run_id: "b", content: "第二答" })];
  vi.mocked(sessionsApi.get).mockResolvedValue({ ...session, messages });
  render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
  const buttons = await screen.findAllByRole("button", { name: "查看分析过程" });
  expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
  fireEvent.click(buttons[0]);
  expect(screen.getByRole("complementary", { name: "分析规划" })).toHaveTextContent("第一问");
  fireEvent.click(buttons[1]);
  expect(screen.getByRole("complementary", { name: "分析规划" })).toHaveTextContent("第二问");
  expect(telemetryApi.sources).toHaveBeenCalledOnce();
});

it("restores authoritative plan receipts after settlement even if the live plan event was missing", async () => {
  const run = await pendingRun();
  fireEvent.click(screen.getByRole("button", { name: "折叠分析规划" }));
  fireEvent.click(screen.getByRole("button", { name: "展开分析规划" }));
  vi.mocked(sessionsApi.get).mockResolvedValue({ ...session, messages: [
    message({ id: 1, run_id: "r", tool_calls_json: [{ id: "p", name: "update_plan", arguments: "{}" }] }),
    message({ id: 2, run_id: "r", role: "tool_result", tool_call_id: "p", details_json: {
      status: "ok", goal: "来自完整历史回执", steps: [{ id: "s", title: "核验完成", status: "done" }],
    } }), message({ id: 3, run_id: "r", content: "已核验" }),
  ] });
  run.emit(endEvent);
  await run.settle();
  expect(screen.getByRole("complementary", { name: "分析规划" })).toHaveTextContent("来自完整历史回执");
  expect(screen.getByRole("complementary", { name: "分析规划" })).toHaveTextContent("总耗时 1.2 秒");
});
it("keeps an interrupted user-only history recoverable", async () => {
  vi.mocked(sessionsApi.get).mockResolvedValue({ ...session, messages: [message({ role: "user", content: "尚未处理的问题" })] });
  render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
  expect(await screen.findByText("分析已中断，尚无最终回答。")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "继续生成" })).toBeEnabled();
  expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
});

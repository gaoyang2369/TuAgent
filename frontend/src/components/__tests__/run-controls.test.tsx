import { ApiError } from "../../api/client";
import { mergeHistory } from "../../lib/sessionHistory";
import {
  act,
  within,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAuth } from "../../store/auth";
import { tokens } from "../../test/fixtures";
import WorkspacePage from "../../pages/WorkspacePage";
import { sessionsApi } from "../../api/sessions";
import { telemetryApi } from "../../api/telemetry";
import { streamRun } from "../../api/sse";
import type { HistoryPage } from "../../api/types";
import type { RunEvent } from "../../api/sse";
import { TelemetryOverviewProvider } from "../../lib/telemetryOverview";
import { monitorOverview } from "../../test/monitorFixtures";
import { diagnosis, message } from "../../test/fixtures";
vi.mock("../../api/sse", () => ({ streamRun: vi.fn() }));
vi.mock("../CitationPreview", () => ({ default: () => null }));
const session: HistoryPage = {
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
  older_cursor: null, latest_cursor: null, replaced: false,
};
beforeEach(() => {
  useAuth.getState().setTokens(tokens);
  vi.spyOn(sessionsApi, "abort").mockResolvedValue({ status: "aborting" });
  vi.spyOn(sessionsApi, "trace").mockRejectedValue(new Error("offline"));
  vi.spyOn(sessionsApi, "list").mockResolvedValue({
    items: [session],
    page: 1,
    page_size: 20,
    total: 1,
  });
  vi.spyOn(sessionsApi, "history").mockResolvedValue(session);
  vi.spyOn(telemetryApi, "sources").mockResolvedValue({ items: [] });
  Element.prototype.scrollIntoView = vi.fn();
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute("open", ""); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute("open"); };
});
async function send() {
  const view = render(
    <MemoryRouter initialEntries={["/workspace?session=s"]}>
      <WorkspacePage />
    </MemoryRouter>,
  );
  await screen.findByRole("textbox", { name: "诊断问题" });
  fireEvent.change(screen.getByRole("textbox", { name: "诊断问题" }), {
    target: { value: "分析故障" },
  });
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  return view;
}
function CurrentUrl() {
  const location = useLocation();
  return <output>{location.pathname}{location.search}</output>;
}
describe("draft conversation", () => {
  it("creates only on send, retains the target on retry, and starts the stream once", async () => {
    const create = vi.spyOn(sessionsApi, "create").mockRejectedValueOnce(new Error("创建失败")).mockResolvedValue(session);
    const update = vi.spyOn(sessionsApi, "update");
    vi.mocked(telemetryApi.sources).mockResolvedValue({ items: [{ table_name: "sim_normal",
      display_name: "泵站电机", device_id: "DEV-01", model_series: "G120", description: "", profile_version: "1" }] });
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _text, emit) => emit(endEvent));
    render(<MemoryRouter initialEntries={["/workspace"]}><WorkspacePage /><CurrentUrl /></MemoryRouter>);
    const input = screen.getByRole("textbox", { name: "诊断问题" });
    expect(input).toHaveFocus();
    fireEvent.click(screen.getByRole("button", { name: "目标设备" }));
    fireEvent.click(await screen.findByRole("button", { name: /泵站电机/ }));
    expect(create).not.toHaveBeenCalled();
    expect(update).not.toHaveBeenCalled();
    fireEvent.change(input, { target: { value: "检查状态" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(await screen.findByRole("alert")).toHaveTextContent("创建失败");
    expect(input).toHaveValue("检查状态");
    expect(streamRun).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.keyDown(input, { key: "Enter" });
    await screen.findByText("/workspace?session=s");
    expect(create).toHaveBeenCalledTimes(2);
    expect(create).toHaveBeenLastCalledWith({ default_source: "sim_normal" });
    expect(streamRun).toHaveBeenCalledExactlyOnceWith("s", "检查状态", expect.any(Function), expect.any(AbortSignal), expect.any(String));
    await waitFor(() => expect(input).toBeEnabled());
    expect(sessionsApi.history).toHaveBeenCalledTimes(1);
  });
  it("opens a fresh draft from the sidebar and sends a suggestion directly", async () => {
    const create = vi.spyOn(sessionsApi, "create").mockResolvedValue(session);
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _text, emit) => emit(endEvent));
    render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /><CurrentUrl /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "展开会话侧栏" }));
    fireEvent.click(screen.getByRole("button", { name: "新建诊断会话" }));
    expect(screen.getByRole("textbox", { name: "诊断问题" })).toHaveFocus();
    expect(create).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /近一周运行状态报告/ }));
    await screen.findByText("/workspace?session=s");
    expect(create).toHaveBeenCalledExactlyOnceWith({ default_source: null });
    expect(streamRun).toHaveBeenCalledTimes(1);
  });
});
it("groups sessions, manages another row in place and returns to draft on archiving the current row", async () => {
  const daysAgo = (days: number) => new Date(Date.now() - days * 86400_000).toISOString();
  let rows = [{ ...session, updated_at: daysAgo(0) }, { ...session, id: "other", title: "旧报告", total_tokens: 349000, updated_at: daysAgo(3) },
    { ...session, id: "older", title: "早期检查", updated_at: daysAgo(10) }];
  vi.mocked(sessionsApi.list).mockImplementation(async () => ({ items: rows, total: rows.length, page: 1, page_size: 20 }));
  const update = vi.spyOn(sessionsApi, "update").mockImplementation(async (id, data) => {
    rows = rows.map((row) => row.id === id ? { ...row, ...data } : row);
    return rows.find((row) => row.id === id)!;
  });
  const reset = vi.spyOn(sessionsApi, "reset").mockResolvedValue(session);
  const archive = vi.spyOn(sessionsApi, "delete").mockImplementation(async (id) => { rows = rows.filter((row) => row.id !== id); });
  render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /><CurrentUrl /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("button", { name: "展开会话侧栏" }));
  expect(within(screen.getByRole("region", { name: "今天" })).getByText(session.title)).toBeVisible();
  expect(screen.getByRole("region", { name: "近 7 天" })).toHaveTextContent("349k Token");
  expect(screen.getByRole("region", { name: "更早" })).toHaveTextContent("早期检查");
  expect(screen.getByLabelText("会话列表")).not.toHaveTextContent("0 条消息");
  function menu(title: string, item: string) {
    fireEvent.click(screen.getByRole("button", { name: title + "的操作" }));
    fireEvent.click(screen.getByRole("menuitem", { name: item }));
  }
  menu("旧报告", "重命名会话");
  let input = screen.getByRole("textbox", { name: "侧栏会话标题" });
  fireEvent.keyDown(input, { key: "Escape" });
  expect(update).not.toHaveBeenCalled();
  menu("旧报告", "重命名会话");
  input = screen.getByRole("textbox", { name: "侧栏会话标题" });
  fireEvent.change(input, { target: { value: "整改记录" } });
  fireEvent.submit(input.closest("form")!);
  await screen.findByText("整改记录");
  expect(update).toHaveBeenCalledWith("other", { title: "整改记录" });
  menu("整改记录", "重置会话");
  fireEvent.click(screen.getByRole("button", { name: "确认" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  expect(reset).toHaveBeenCalledWith("other");
  menu("整改记录", "归档会话");
  fireEvent.click(screen.getByRole("button", { name: "确认" }));
  await waitFor(() => expect(screen.queryByText("整改记录")).toBeNull());
  expect(archive).toHaveBeenCalledWith("other");
  expect(screen.getByText("/workspace?session=s")).toBeVisible();
  expect(sessionsApi.history).toHaveBeenCalledTimes(1);
  menu(session.title, "归档会话");
  fireEvent.click(screen.getByRole("button", { name: "确认" }));
  await screen.findByText("/workspace");
  expect(screen.getByRole("textbox", { name: "诊断问题" })).toHaveFocus();
});
it("closes an inline rename on outside focus and preserves a failed submission for retry", async () => {
  let rejectSave!: (error: Error) => void;
  const update = vi.spyOn(sessionsApi, "update").mockImplementationOnce(() =>
    new Promise((_resolve, reject) => { rejectSave = reject; })).mockResolvedValue(session);
  render(<MemoryRouter initialEntries={["/workspace"]}><WorkspacePage /></MemoryRouter>);
  async function edit() {
    fireEvent.click(await screen.findByRole("button", { name: session.title + "的操作" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "重命名会话" }));
    return screen.getByRole("textbox", { name: "侧栏会话标题" });
  }
  const outside = screen.getByRole("textbox", { name: "搜索会话" });
  const first = await edit();
  fireEvent.change(first, { target: { value: "放弃修改" } });
  act(() => outside.focus());
  expect(first).not.toBeInTheDocument();
  const second = await edit();
  fireEvent.change(second, { target: { value: "  " } });
  expect(screen.getByRole("button", { name: "保存会话标题" })).toBeDisabled();
  const cancel = screen.getByRole("button", { name: "取消重命名" });
  act(() => cancel.focus());
  expect(second).toBeInTheDocument();
  fireEvent.click(cancel);
  expect(second).not.toBeInTheDocument();
  expect(update).not.toHaveBeenCalled();
  const input = await edit();
  fireEvent.change(input, { target: { value: " 新名称 " } });
  const save = screen.getByRole("button", { name: "保存会话标题" });
  act(() => save.focus());
  fireEvent.click(save);
  act(() => outside.focus());
  expect(input).toBeInTheDocument();
  await act(async () => rejectSave(new Error("保存失败")));
  expect(input).toHaveValue(" 新名称 ");
  fireEvent.click(save);
  await waitFor(() => expect(input).not.toBeInTheDocument());
  expect(update).toHaveBeenCalledTimes(2);
  expect(update).toHaveBeenLastCalledWith(session.id, { title: "新名称" });
});
it("recommends active events automatically and scopes explicit recommendations to the selected device", async () => {
  const overview = monitorOverview();
  vi.spyOn(telemetryApi, "overview").mockResolvedValue(overview);
  vi.mocked(telemetryApi.sources).mockResolvedValue({ items: overview.items.map((item) =>
    ({ ...item, description: "", profile_version: "1" })) });
  render(<MemoryRouter><TelemetryOverviewProvider><WorkspacePage /></TelemetryOverviewProvider></MemoryRouter>);
  expect(await screen.findByRole("button", { name: /排查活跃故障.*3#.*F30002/ })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "目标设备" }));
  fireEvent.click(await screen.findByRole("button", { name: /2# 变频电机.*DEV-02/ }));
  expect(screen.getByRole("button", { name: /排查活跃报警.*2#.*A07910/ })).toBeVisible();
  expect(screen.getByText("生成 2# 变频电机 近一周运行状态报告")).toBeVisible();
  expect(screen.getByText("查询 A07910 报警原因与排查步骤")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "目标设备" }));
  fireEvent.click(await screen.findByRole("button", { name: /1# 变频电机.*DEV-01/ }));
  const prompt = "检查 1# 变频电机 最近 1 小时运行状态";
  expect(screen.queryByRole("button", { name: /排查活跃/ })).not.toBeInTheDocument();
  expect(screen.getByText("查询 F30002 故障原因与排查步骤")).toBeVisible();
  const create = vi.spyOn(sessionsApi, "create").mockResolvedValue(session);
  vi.mocked(streamRun).mockImplementationOnce(async (_id, _text, emit) => emit(endEvent));
  fireEvent.click(screen.getByRole("button", { name: "运行状态 " + prompt }));
  await waitFor(() => expect(streamRun).toHaveBeenCalledExactlyOnceWith(session.id, prompt, expect.any(Function), expect.any(AbortSignal), expect.any(String)));
  expect(create).toHaveBeenCalledExactlyOnceWith({ default_source: "sim_normal" });
});
it("makes room for the plan below 1360px on open and resize", async () => {
  const width = window.innerWidth;
  const resize = (value: number) => {
    Object.defineProperty(window, "innerWidth", { configurable: true, value });
    fireEvent(window, new Event("resize"));
  };
  try {
    resize(1360);
    render(<MemoryRouter><WorkspacePage /></MemoryRouter>);
    fireEvent.click(screen.getByRole("button", { name: "展开分析规划" }));
    expect(screen.getByLabelText("会话列表")).toBeVisible();
    resize(1359);
    expect(screen.queryByLabelText("会话列表")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    expect(screen.getByLabelText("会话列表")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "展开分析规划" }));
    expect(screen.queryByLabelText("会话列表")).toBeNull();
    await waitFor(() => expect(telemetryApi.sources).toHaveBeenCalled());
  } finally { resize(width); }
});
describe("run controls", () => {
  it("stops immediately before run_start and notifies a late run id", async () => {
    let emit!: (event: RunEvent) => void, signal!: AbortSignal;
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback, abortSignal) => {
      emit = callback; signal = abortSignal;
      await new Promise<void>((_resolve, reject) => abortSignal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError"))));
    });
    await send();
    const stop = screen.getByRole("button", { name: "停止生成" });
    expect(stop).toBeEnabled();
    await act(async () => fireEvent.click(stop));
    expect(signal.aborted).toBe(true);
    expect(screen.getByRole("textbox", { name: "诊断问题" })).toBeEnabled();
    expect(screen.getByRole("alert")).toHaveTextContent("已停止生成");
    act(() => emit({ event: "run_start", data: { run_id: "late", session_id: "s", started_at: "" } }));
    expect(sessionsApi.abort).toHaveBeenCalledWith("late");
  });
  it("aborts both the fetch and backend when an active conversation unmounts", async () => {
    let signal!: AbortSignal;
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback, abortSignal) => {
      signal = abortSignal;
      callback({ event: "run_start", data: { run_id: "running", session_id: "s", started_at: "" } });
      await new Promise<void>((_resolve, reject) => abortSignal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError"))));
    });
    const view = await send();
    await act(async () => view.unmount());
    expect(signal.aborted).toBe(true);
    expect(sessionsApi.abort).toHaveBeenCalledExactlyOnceWith("running");
  });
  it("keeps stop effective while reading settled history without cancelling an already ended backend run", async () => {
    let signal: AbortSignal | undefined;
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockImplementationOnce(async (_id, _cursor, abortSignal) => {
      signal = abortSignal;
      return new Promise<HistoryPage>((_resolve, reject) => abortSignal!.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError"))));
    });
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback) => callback(endEvent));
    await send();
    await waitFor(() => expect(signal).toBeDefined());
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "停止生成" })));
    expect(signal!.aborted).toBe(true);
    expect(sessionsApi.abort).not.toHaveBeenCalled();
    expect(screen.getByRole("textbox", { name: "诊断问题" })).toBeEnabled();
  });
  it.each([0, 79, 80, 400])("follows streaming only when the previous bottom distance is <80px (%s)", async (distance) => {
    let emit!: (event: RunEvent) => void, finish!: () => void;
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback) => { emit = callback; await new Promise<void>((resolve) => { finish = resolve; }); });
    await send();
    const scroller = document.querySelector(".chat-messages")!;
    Object.defineProperties(scroller, { scrollHeight: { configurable: true, value: 2000, writable: true }, clientHeight: { configurable: true, value: 500 } });
    scroller.scrollTop = 1500 - distance;
    fireEvent.scroll(scroller);
    Object.defineProperty(scroller, "scrollHeight", { value: 2500 });
    act(() => emit({ event: "text_delta", data: { run_id: "r", turn: 1, delta: "新文本" } }));
    expect(scroller.scrollTop).toBe(distance < 80 ? 2500 : 1500 - distance);
    await act(async () => { emit(endEvent); finish(); });
  });
  it("renames from the latest automatic title and cancels drafts using Escape or Cancel", async () => {
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockResolvedValue({ ...session, title: "自动生成的设备报告" });
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, callback) => callback(endEvent));
    const update = vi.spyOn(sessionsApi, "update");
    await send();
    fireEvent.click(await screen.findByRole("button", { name: "自动生成的设备报告" }));
    const title = screen.getByRole("textbox", { name: "会话标题" });
    expect(title).toHaveValue("自动生成的设备报告");
    fireEvent.change(title, { target: { value: "未保存" } });
    fireEvent.keyDown(title, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "自动生成的设备报告" }));
    expect(screen.getByRole("textbox", { name: "会话标题" })).toHaveValue("自动生成的设备报告");
    fireEvent.click(screen.getByRole("button", { name: "取消" }));
    expect(update).not.toHaveBeenCalled();
  });
  it("confirms reset and clears the open historical planning panel", async () => {
    vi.mocked(sessionsApi.history).mockResolvedValue({ ...session, messages: [message({ content: "历史报告" })] });
    const reset = vi.spyOn(sessionsApi, "reset").mockResolvedValue(session);
    render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "展开分析规划" }));
    fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "重置会话" }));
    expect(reset).not.toHaveBeenCalled();
    vi.mocked(sessionsApi.history).mockResolvedValue(session);
    fireEvent.click(within(screen.getByRole("dialog", { name: "重置会话" })).getByRole("button", { name: "确认" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(reset).toHaveBeenCalledWith("s");
    expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
    expect(screen.queryByText("历史报告")).not.toBeInTheDocument();
  });
  it("offers copy/export only for final assistant answers, not user messages or tool narration", async () => {
    vi.mocked(sessionsApi.history).mockResolvedValue({ ...session, messages: [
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
    expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
    act(() => emit({ event: "tool_start", data: { run_id: "r", turn: 1, tool_call_id: "h", tool_name: "summarize_device_health" } }));
    expect(screen.getByRole("complementary", { name: "分析规划" })).toBeInTheDocument();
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
    vi.mocked(sessionsApi.history).mockImplementation(async (id) => id === "history" ? history : session);
    render(<MemoryRouter initialEntries={["/workspace?session=history"]}><WorkspacePage /></MemoryRouter>);
    fireEvent.click(await screen.findByRole("button", { name: "展开分析规划" }));
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    fireEvent.click(within(screen.getByLabelText("会话列表")).getByRole("button", { name: "测试会话" }));
    expect(await screen.findByRole("button", { name: "展开分析规划" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    fireEvent.click(within(screen.getByLabelText("会话列表")).getByRole("button", { name: "历史会话" }));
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
    expect(vi.mocked(streamRun).mock.calls[1][4]).not.toBe(vi.mocked(streamRun).mock.calls[0][4]);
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
    expect(sessionsApi.abort).not.toHaveBeenCalled();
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
  expect(chat).not.toHaveTextContent("我先查询");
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
  expect(within(chat).getAllByRole("button", { name: /步分析 · 查看过程/ })).toHaveLength(1);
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
    message({ id: 2, seq_no: 2, run_id: "a", tool_calls_json: [{ id: "t", name: "query_telemetry", arguments: "{}" }] }),
    message({ id: 5, seq_no: 2, run_id: "a", role: "tool_result", tool_call_id: "t" }),
    message({ id: 6, seq_no: 2, run_id: "a", content: "第一答" }),
    message({ id: 3, seq_no: 3, run_id: "b", role: "user", content: "第二问" }),
    message({ id: 4, seq_no: 4, run_id: "b", tool_calls_json: [{ id: "t", name: "search_manual", arguments: "{}" }] }),
    message({ id: 7, seq_no: 4, run_id: "b", role: "tool_result", tool_call_id: "t" }),
    message({ id: 8, seq_no: 4, run_id: "b", content: "第二答" })];
  vi.mocked(sessionsApi.history).mockResolvedValue({ ...session, messages });
  render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
  const buttons = await screen.findAllByRole("button", { name: /步分析 · 查看过程/ });
  expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
  fireEvent.click(buttons[0]);
  expect(screen.getByRole("complementary", { name: "分析规划" })).toHaveTextContent("第一问");
  fireEvent.click(buttons[1]);
  expect(screen.getByRole("complementary", { name: "分析规划" })).toHaveTextContent("第二问");
  expect(telemetryApi.sources).toHaveBeenCalledOnce();
});

it("restores authoritative plan receipts after settlement even if the live plan event was missing", async () => {
  const run = await pendingRun();
  run.emit(planEvent);
  fireEvent.click(screen.getByRole("button", { name: "折叠分析规划" }));
  fireEvent.click(screen.getByRole("button", { name: "展开分析规划" }));
  vi.mocked(sessionsApi.history).mockResolvedValue({ ...session, messages: [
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
  vi.mocked(sessionsApi.history).mockResolvedValue({ ...session, messages: [message({ role: "user", content: "尚未处理的问题" })] });
  render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);
  expect(await screen.findByText("分析已中断，尚无最终回答。")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "继续生成" })).toBeEnabled();
  expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
});

it("retains streamed answers on stop and clears temporary state after refreshing settlement", async () => {
  const run = await pendingRun();
  run.emit(planEvent);
  run.emit({ event: "text_delta", data: { run_id: "r", turn: 1, delta: "# 已输出的运行结论\n\n电压波动平稳。" } });
  fireEvent.click(screen.getByRole("button", { name: "停止生成" }));
  await run.settle();
  expect(document.querySelector(".chat-messages")).toHaveTextContent("已输出的运行结论");
  expect(screen.getByRole("button", { name: "复制回答" })).toBeEnabled();
  vi.mocked(sessionsApi.history).mockResolvedValue({ ...session, messages: [message({ content: "服务端已结算" })] });
  fireEvent.click(screen.getByRole("button", { name: "刷新会话结算状态" }));
  expect(await screen.findByText("服务端已结算")).toBeInTheDocument();
  expect(document.querySelector(".chat-messages")).not.toHaveTextContent("已输出的运行结论");
  expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /步分析 · 查看过程/ })).not.toBeInTheDocument();
});

it("never opens analysis or offers a process link for a zero-tool answer", async () => {
  const run = await pendingRun();
  run.emit({ event: "turn_start", data: { run_id: "r", turn: 1 } });
  run.emit({ event: "text_delta", data: { run_id: "r", turn: 1, delta: "你好" } });
  run.emit(endEvent);
  expect(document.querySelector(".chat-messages")).toHaveTextContent("你好");
  expect(screen.queryByRole("complementary", { name: "分析规划" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /查看过程/ })).not.toBeInTheDocument();
  await run.settle();
});

describe("paged workspace history", () => {
  const tail = { ...session, message_count: 4, older_cursor: "3:b", latest_cursor: "4:b", messages: [
    message({ id: 3, seq_no: 3, role: "user", run_id: "b", content: "最近问题" }),
    message({ id: 4, seq_no: 4, run_id: "b", content: "最近回答" }),
  ] };
  const older = { ...session, message_count: 4, messages: [
    message({ id: 1, seq_no: 1, role: "user", run_id: null, content: "更早问题" }),
    message({ id: 2, seq_no: 2, run_id: null, content: "更早回答" }),
  ] };
  const open = () => render(<MemoryRouter initialEntries={["/workspace?session=s"]}><WorkspacePage /></MemoryRouter>);

  it("merges repeated pages in sequence and retains the other end and the server count", () => {
    const previous = mergeHistory(tail, older, "older");
    expect(mergeHistory(previous, older, "older")).toEqual(previous);
    const delta = { ...session, message_count: 6, latest_cursor: "6:c", messages: [
      message({ id: 5, seq_no: 5, role: "user", run_id: "c" }), message({ id: 6, seq_no: 6, run_id: "c" }),
    ] };
    const appended = mergeHistory(tail, delta, "newer");
    expect(appended.older_cursor).toBe("3:b");
    expect(appended.message_count).toBe(6);
    expect(appended.messages).toHaveLength(4);
    expect(mergeHistory(appended, delta, "newer")).toEqual(appended);
    expect(mergeHistory(previous, delta, "newer").messages.map(m => m.seq_no)).toEqual([1,2,3,4,5,6]);
    expect(mergeHistory(tail, { ...older, replaced: true }, "older").messages).toEqual(older.messages);
  });

  it("refreshes after a broken stream from the loaded tail even after prepending old history", async () => {
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(tail).mockResolvedValueOnce(older)
      .mockResolvedValueOnce({ ...session, latest_cursor: "5:c", message_count: 5, messages: [
        message({ id: 5, seq_no: 5, run_id: "c", role: "user", content: "已提交的问题" }),
      ] });
    vi.mocked(streamRun).mockResolvedValueOnce(undefined);
    open();
    const input = await screen.findByRole("textbox", { name: "诊断问题" });
    fireEvent.change(input, { target: { value: "保留草稿" } });
    fireEvent.click(screen.getByText("加载更早的消息"));
    await screen.findByText("更早回答");
    expect(input).toHaveValue("保留草稿");
    fireEvent.click(screen.getByText("开始诊断"));
    fireEvent.click(await screen.findByText("刷新会话结算状态"));
    await screen.findByText("继续生成");
    expect(sessionsApi.history).toHaveBeenNthCalledWith(3, "s", { after: "4:b" }, expect.any(AbortSignal));
    expect(sessionsApi.history).toHaveBeenLastCalledWith("s", { after: "5:c" }, undefined);
    expect(screen.getByText("重试原请求")).toBeEnabled();
    for (const text of ["更早回答","最近回答","已提交的问题"]) expect(screen.getAllByText(text)).toHaveLength(1);
  });

  it.each(["reset", "switch"])("discards a delayed older page on %s", async (operation) => {
    const next = { ...session, id: operation === "reset" ? "s" : "other", title: "另一会话",
      messages: [message({ content: "重新读取" })] };
    vi.mocked(sessionsApi.list).mockResolvedValue({ items: [session, ...(operation === "switch" ? [next] : [])],
      page: 1, page_size: 20, total: 2 });
    let deliver!: (value: HistoryPage) => void;
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(tail)
      .mockImplementationOnce(() => new Promise(resolve => { deliver = resolve; }))
      .mockResolvedValueOnce(next);
    vi.spyOn(sessionsApi, "reset").mockResolvedValue(session);
    open();
    fireEvent.click(await screen.findByText("加载更早的消息"));
    fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
    if (operation === "reset") {
      fireEvent.click(screen.getByRole("button", { name: "测试会话的操作" }));
      fireEvent.click(screen.getByRole("menuitem", { name: "重置会话" }));
      fireEvent.click(screen.getByRole("button", { name: "确认" }));
    } else {
      fireEvent.click(screen.getByRole("button", { name: "另一会话" }));
    }
    await screen.findByText("重新读取");
    await act(async () => deliver(older));
    expect(screen.queryByText("更早回答")).not.toBeInTheDocument();
    expect(screen.queryByText("最近回答")).not.toBeInTheDocument();
    expect(screen.getByText("重新读取")).toBeVisible();
  });

  it("hides retained history when the next read is denied", async () => {
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(tail)
      .mockRejectedValueOnce(new ApiError(403, "FORBIDDEN", "设备已撤权"));
    open();
    fireEvent.click(await screen.findByText("加载更早的消息"));
    await screen.findByText(/设备已撤权/);
    expect(screen.queryByText("最近回答")).not.toBeInTheDocument();
  });
});

it("assigns a fresh key to identical new questions and ignores concurrent submissions", async () => {
  const run = await pendingRun();
  const input = screen.getByRole("textbox", { name: "诊断问题" });
  fireEvent.submit(input.closest("form")!);
  expect(streamRun).toHaveBeenCalledOnce();
  run.emit(endEvent);
  await run.settle();
  vi.mocked(streamRun).mockImplementationOnce(async (_id, _text, emit) => emit(endEvent));
  fireEvent.change(input, { target: { value: "分析故障" } });
  await act(async () => fireEvent.keyDown(input, { key: "Enter" }));
  const calls = vi.mocked(streamRun).mock.calls;
  expect(calls.map(c => c[1])).toEqual(["分析故障", "分析故障"]);
  expect(new Set(calls.map(c => c[4])).size).toBe(2);
  for (const call of calls) expect(call[4]).toMatch(/^[!-~]{1,128}$/);
});

describe("confirming an interrupted submission", () => {
  const start: RunEvent = { event: "run_start", data: { run_id: "r", session_id: "s", started_at: "" } };
  const answer = { ...session, messages: [message({ run_id: "r", content: "结算回答" })] };
  const refresh = () => screen.getByText("刷新会话结算状态");
  const input = () => screen.getByRole("textbox", { name: "诊断问题" });

  it("does not infer a match from identical text and retries only the saved POST", async () => {
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockResolvedValueOnce({
      ...session, messages: [message({ role: "user", run_id: "other", content: "分析故障" }),
        message({ id: 2, seq_no: 2, run_id: "other", content: "其他回答" })],
    }).mockResolvedValue(answer);
    vi.mocked(streamRun).mockRejectedValueOnce(new TypeError("offline"))
      .mockImplementationOnce(async (_id, _prompt, emit) => emit(endEvent));
    await send();
    await screen.findByText("其他回答");
    expect(screen.getByRole("alert")).toHaveTextContent("尚未确认");
    expect(screen.getByText(/可能首次执行/)).toBeVisible();
    expect(sessionsApi.trace).not.toHaveBeenCalled();
    expect(streamRun).toHaveBeenCalledOnce();
    fireEvent.change(input(), { target: { value: "新草稿" } });
    const button = screen.getByText("重试原请求");
    fireEvent.click(button);
    fireEvent.click(button);
    await screen.findByText("结算回答");
    const calls = vi.mocked(streamRun).mock.calls;
    expect(calls).toHaveLength(2);
    expect(calls[1][4]).toBe(calls[0][4]);
    expect(calls[1][1]).toBe("分析故障");
    expect(input()).toHaveValue("新草稿");
  });

  it("confirms only the matching final answer even when a later run exists", async () => {
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, emit) => emit(start));
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockResolvedValue({
      ...session, messages: [...answer.messages, message({ id: 2, seq_no: 2, run_id: "other", content: "更晚" })],
    });
    await send();
    await screen.findByText(/已从会话历史确认/);
    expect(screen.getAllByText("结算回答")).toHaveLength(1);
    expect(screen.queryByText("重试原请求")).toBeNull();
    expect(streamRun).toHaveBeenCalledOnce();
    expect(sessionsApi.trace).not.toHaveBeenCalled();
    expect(input()).toHaveValue("");
  });

  it("distinguishes a running checkpoint from cancellation and continues with a new key", async () => {
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, emit) => emit(start))
      .mockRejectedValueOnce(new TypeError("offline"))
      .mockImplementationOnce(async (_id, _prompt, emit) => emit(endEvent));
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockResolvedValue({
      ...session, messages: [message({ role: "user", run_id: "r", content: "分析故障" })],
    });
    vi.mocked(sessionsApi.trace).mockResolvedValueOnce({ run_id: "r", session_id: "s", status: "running" })
      .mockResolvedValueOnce({ run_id: "r", session_id: "s", status: "cancelled" });
    await send();
    await screen.findByText(/仍在运行/);
    expect(screen.queryByText("继续生成")).toBeNull();
    expect(screen.queryByText("重试原请求")).toBeNull();
    fireEvent.click(refresh());
    await screen.findByText(/运行已取消/);
    fireEvent.click(screen.getByText("继续生成"));
    fireEvent.click(await screen.findByText("重试原请求"));
    await waitFor(() => expect(input()).toBeEnabled());
    const calls = vi.mocked(streamRun).mock.calls;
    expect(calls.map(c => c[1])).toEqual(["分析故障", null, null]);
    expect(calls[1][4]).not.toBe(calls[0][4]);
    expect(calls[2][4]).toBe(calls[1][4]);
    expect(sessionsApi.abort).not.toHaveBeenCalled();
  });

  it.each(["SESSION_BUSY", "IDEMPOTENCY_CONFLICT"])("stops on %s without replacing the key", async code => {
    vi.mocked(streamRun).mockRejectedValueOnce(new ApiError(409, code, code));
    await send();
    expect(await screen.findByRole("alert")).toHaveTextContent(code === "SESSION_BUSY" ? "正在运行" : "冲突");
    expect(screen.queryByText("重试原请求")).toBeNull();
    await act(async () => fireEvent.click(refresh()));
    expect(sessionsApi.history).toHaveBeenCalledTimes(2);
    expect(streamRun).toHaveBeenCalledOnce();
  });

  it.each([401, 403, 404])("hides loaded content after a %s rejection", async status => {
    vi.mocked(sessionsApi.history).mockResolvedValue(answer);
    vi.mocked(streamRun).mockRejectedValueOnce(new ApiError(status, "ACCESS", "已拒绝"));
    await send();
    await screen.findByText(/已拒绝/);
    expect(screen.queryByText("结算回答")).toBeNull();
    expect(screen.queryByText("重试原请求")).toBeNull();
    expect(sessionsApi.history).toHaveBeenCalledOnce();
  });

  it("keeps the known terminal state even if the transport and the subsequent read both fail", async () => {
    vi.mocked(streamRun).mockImplementationOnce(async (_id, _prompt, emit) => {
      emit(endEvent);
      throw new TypeError("offline");
    });
    vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue(answer);
    await send();
    await screen.findByText(/已完成，历史刷新失败/);
    expect(screen.queryByText("重试原请求")).toBeNull();
    fireEvent.change(input(), { target: { value: "保留内容" } });
    fireEvent.click(refresh());
    await screen.findByText("结算回答");
    expect(streamRun).toHaveBeenCalledOnce();
    expect(input()).toHaveValue("保留内容");
  });
});

it("drops the old request on cursor replacement, without losing the draft", async () => {
  vi.mocked(sessionsApi.history).mockResolvedValueOnce({ ...session, latest_cursor: "1:old",
    messages: [message({ content: "旧结论" })] }).mockResolvedValueOnce({ ...session, replaced: true });
  vi.mocked(streamRun).mockRejectedValueOnce(new Error("offline"));
  await send();
  await waitFor(() => expect(screen.queryByText("旧结论")).toBeNull());
  expect(screen.queryByText("重试原请求")).toBeNull();
  expect(screen.getByRole("textbox", { name: "诊断问题" })).toHaveValue("分析故障");
  expect(streamRun).toHaveBeenCalledOnce();
});

it.each(["reset", "switch"])("ignores late confirmation after %s and discards the old key", async change => {
  const next = { ...session, id: change === "switch" ? "s2" : "s", title: "新会话",
    messages: [message({ content: "当前内容" })] };
  vi.mocked(sessionsApi.list).mockResolvedValue({ items: [session, ...(change === "switch" ? [next] : [])],
    page: 1, page_size: 20, total: 2 });
  let deliver!: (value: HistoryPage) => void;
  vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockResolvedValueOnce(session)
    .mockImplementationOnce(() => new Promise(resolve => { deliver = resolve; })).mockResolvedValue(next);
  vi.spyOn(sessionsApi, "reset").mockResolvedValue(session);
  vi.mocked(streamRun).mockResolvedValueOnce(undefined);
  await send();
  await screen.findByText("重试原请求");
  fireEvent.click(screen.getByText("刷新会话结算状态"));
  fireEvent.click(screen.getByRole("button", { name: "展开会话侧栏" }));
  if (change === "reset") {
    fireEvent.click(screen.getByRole("button", { name: "测试会话的操作" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "重置会话" }));
    fireEvent.click(screen.getByRole("button", { name: "确认" }));
  } else fireEvent.click(screen.getByRole("button", { name: "新会话" }));
  await screen.findByText("当前内容");
  await act(async () => deliver({ ...session, messages: [message({ content: "迟到回答" })] }));
  expect(screen.queryByText("迟到回答")).toBeNull();
  expect(screen.queryByText("重试原请求")).toBeNull();
  expect(streamRun).toHaveBeenCalledOnce();
});

it("uses the busy run id for manual confirmation and stops after access is revoked", async () => {
  vi.mocked(streamRun).mockRejectedValueOnce(new Error("offline"))
    .mockRejectedValueOnce(new ApiError(409, "SESSION_BUSY", "忙碌", undefined, "busy"));
  vi.mocked(sessionsApi.history).mockResolvedValue({ ...session, messages: [message({ content: "原有回答" })] });
  vi.mocked(sessionsApi.trace).mockRejectedValueOnce(new ApiError(404, "NOT_FOUND", "不可见"));
  await send();
  fireEvent.click(await screen.findByText("重试原请求"));
  await screen.findByText(/会话正在运行/);
  expect(screen.queryByText("重试原请求")).toBeNull();
  fireEvent.click(screen.getByText("刷新会话结算状态"));
  await screen.findByText(/不可见/);
  expect(sessionsApi.trace).toHaveBeenCalledWith("busy", undefined);
  expect(screen.queryByText("原有回答")).toBeNull();
  expect(streamRun).toHaveBeenCalledTimes(2);
});

it("replaces a partial reply on replay and ignores late frames from the original connection", async () => {
  let late!: (event: RunEvent) => void;
  const start = { run_id: "r", session_id: "s", started_at: "" };
  const partial: RunEvent = { event: "text_delta", data: { run_id: "r", turn: 1, delta: "原片段" } };
  vi.mocked(streamRun).mockImplementationOnce(async (_id, _text, emit) => {
    late = emit;
    emit({ event: "run_start", data: start });
    emit(partial);
  }).mockImplementationOnce(async (_id, _text, emit) => {
    emit({ event: "run_start", data: { ...start, replayed: true } });
    late(partial);
    emit({ event: "text_delta", data: { run_id: "r", turn: 1, delta: "完整回答" } });
    emit(endEvent);
  });
  vi.mocked(sessionsApi.history).mockResolvedValueOnce(session).mockResolvedValueOnce(session)
    .mockRejectedValueOnce(new Error("offline"));
  await send();
  await screen.findByText("原片段");
  fireEvent.click(await screen.findByText("重试原请求"));
  await screen.findByText(/历史刷新失败/);
  expect(screen.getAllByText("完整回答")).toHaveLength(1);
  expect(screen.queryByText("重试原请求")).toBeNull();
  expect(document.querySelector(".chat-messages")).not.toHaveTextContent("原片段");
  expect(sessionsApi.abort).not.toHaveBeenCalled();
});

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
import { telemetryApi } from "../../api/telemetry";
import { streamRun } from "../../api/sse";
import type { SessionDetail } from "../../api/types";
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

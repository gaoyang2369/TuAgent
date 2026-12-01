import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { AppNavigation, AuthGuard } from "../AppLayout";
import ToolCallTimeline, { historyTools } from "../ToolCallTimeline";
import { message, tokens } from "../../test/fixtures";
import { useAuth } from "../../store/auth";
beforeEach(() => useAuth.getState().setTokens(tokens));
describe("permissions and history reconstruction", () => {
  it("hides the administrator navigation for engineers", () => {
    render(
      <MemoryRouter>
        <AppNavigation role="engineer" />
      </MemoryRouter>,
    );
    expect(screen.queryByText("管理后台")).not.toBeInTheDocument();
    expect(screen.getByText("诊断工作台")).toBeInTheDocument();
  });
  it("redirects direct administrator routes and expired sessions", () => {
    const view = render(
      <MemoryRouter initialEntries={["/admin"]}>
        <Routes>
          <Route element={<AuthGuard admin />}>
            <Route path="/admin" element={<p>机密管理页</p>} />
          </Route>
          <Route path="/workspace" element={<p>安全工作台</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("安全工作台")).toBeInTheDocument();
    view.unmount();
    useAuth.getState().clear();
    render(
      <MemoryRouter initialEntries={["/workspace"]}>
        <Routes>
          <Route element={<AuthGuard />}>
            <Route path="/workspace" element={<p>工作台</p>} />
          </Route>
          <Route path="/login" element={<p>请登录</p>} />
        </Routes>
      </MemoryRouter>,
    );
    expect(screen.getByText("请登录")).toBeInTheDocument();
  });
  it("pairs parallel calls with their receipts within the same run, preserves failures and raw arguments", () => {
    const tools = historyTools([
      message({
        tool_calls_json: [
          {
            id: "call-1",
            name: "find_code_events",
            arguments: '{"code":"F30002"}',
          },
          { id: "call-2", name: "search_manual", arguments: "{}" },
        ],
      }),
      message({
        id: 2,
        role: "tool_result",
        tool_call_id: "call-2",
        content: "手册未匹配",
        is_error: true,
        error_code: "NOT_FOUND",
      }),
      message({
        id: 3,
        role: "tool_result",
        tool_call_id: "call-1",
        content: "确认一次新触发",
      }),
      message({
        id: 4,
        run_id: "other-run",
        role: "tool_result",
        tool_call_id: "call-1",
        content: "不应匹配",
        is_error: true,
      }),
    ]);
    expect(tools.map((t) => t.state)).toEqual(["success", "error"]);
    render(<ToolCallTimeline tools={tools} />);
    fireEvent.click(screen.getByText("find_code_events"));
    expect(screen.getByText("确认一次新触发")).toBeInTheDocument();
    expect(screen.getByText("NOT_FOUND")).toBeInTheDocument();
    expect(screen.queryByText("不应匹配")).not.toBeInTheDocument();
  });
});

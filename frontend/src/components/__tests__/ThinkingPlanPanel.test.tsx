import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ThinkingPlanPanel from "../ThinkingPlanPanel";
import { message } from "../../test/fixtures";
import { conversationView, processLabel, runProcess } from "../../lib/conversationView";
import type { PlanStep } from "../../api/types";
describe("analysis plan panel", () => {
  it("renders all step statuses, summaries and current Chinese tool action without raw JSON", () => {
    const statuses: PlanStep["status"][] = ["pending", "in_progress", "done", "failed", "skipped"];
    const process = runProcess("r", "sim_normal 健康检查", [{ id: "h", runId: "r", turn: 1, name: "summarize_device_health",
      arguments: '{"secret":"raw"}', state: "running", summary: "raw receipt" }], ["迁入的过程备注"], "running",
      { goal: "sim_normal 健康检查", steps: statuses.map((status) => ({ id: status, title: `检查 ${status}`, status, detail: "阶段摘要" })) }, 1250);
    const close = vi.fn();
    const { container } = render(<ThinkingPlanPanel process={process} onClose={close} />);
    expect(screen.getByText("1# 变频电机 健康检查")).toBeInTheDocument();
    for (const label of ["待执行", "进行中", "已完成", "失败", "已跳过"]) expect(within(screen.getByRole("list", { name: "规划步骤" })).getByText(label)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("设备运行健康统计");
    expect(container.querySelector(".in_progress .spin")).not.toBeNull();
    expect(container.querySelector("details")).not.toHaveAttribute("open");
    expect(container).not.toHaveTextContent("secret");
    expect(container).not.toHaveTextContent("raw receipt");
    fireEvent.click(screen.getByText(/工具记录/));
    expect(container.querySelector("details")).toHaveAttribute("open");
    expect(screen.getByText("迁入的过程备注")).toBeInTheDocument();
    expect(container).toHaveTextContent("总耗时 1.3 秒");
    fireEvent.click(screen.getByRole("button", { name: "关闭分析规划" }));
    expect(close).toHaveBeenCalledOnce();
  });
  it("shows fallback failed steps and an interrupted hint without pretending pending work completed", () => {
    const process = runProcess("r", "检查设备", [{ id: "x", runId: "r", turn: 1, name: "search_manual", arguments: "{}", state: "error" }], [], "interrupted");
    render(<ThinkingPlanPanel process={process} onClose={vi.fn()} />);
    expect(screen.getByText("已中断")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "规划步骤" })).getByText("失败")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByRole("list", { name: "规划步骤" })).toHaveTextContent("检索技术手册片段");
  });
  it("shows a historical MySQL timeout in the step and tool record", () => {
    const { processes: [process] } = conversationView([
      message({ id: 1, seq_no: 1, tool_calls_json: [
        { id: "scan", name: "summarize_device_health", arguments: "{}" },
        { id: "events", name: "find_code_events", arguments: "{}" },
      ] }),
      message({ id: 2, seq_no: 2, role: "tool_result", tool_call_id: "scan", is_error: true,
        error_code: "tool_reported_error", details_json: { status: "read_error" },
        content: '{"status":"read_error","message":"MySQL query timed out (error 3024)"}' }),
      message({ id: 3, seq_no: 3, role: "tool_result", tool_call_id: "events" }),
      message({ id: 4, seq_no: 4, content: "分析结束" }),
    ]);
    expect(processLabel(process)).toBe("已完成 1/2 步分析（1 项异常）· 查看过程");
    const { container } = render(<ThinkingPlanPanel process={process} onClose={vi.fn()} />);
    expect(container.querySelector(".thinking-header .badge")).toHaveTextContent(/^含 1 项异常$/);
    fireEvent.click(screen.getByText(/工具记录/));
    expect(container.querySelector(".plan-records")).toHaveTextContent("数据查询超时，可尝试缩短时间窗");
    expect(container).not.toHaveTextContent("MySQL");
  });
  it("has an intentional empty state", () => {
    render(<ThinkingPlanPanel onClose={vi.fn()} />);
    expect(screen.getByText("暂无任务")).toBeInTheDocument();
    expect(screen.queryByRole("list")).not.toBeInTheDocument();
  });
});

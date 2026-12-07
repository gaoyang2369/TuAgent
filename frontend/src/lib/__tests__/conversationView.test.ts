import { describe, expect, it } from "vitest";
import { conversationView, processLabel, readPlan, runProcess, toolErrorText } from "../conversationView";
import { deviceDisplayName, displayDeviceText } from "../devices";
import { message } from "../../test/fixtures";
import type { Message, Source } from "../../api/types";
const plan = { status: "ok", goal: "检查设备健康", steps: [{ id: "1", title: "汇总运行状态", status: "done" }] };
const call = { id: "same", name: "update_plan", arguments: JSON.stringify({ ...plan, goal: "不可当作回执" }) };
const ordered = (items: Partial<Message>[]) => items.map((item, index) => message({ ...item, id: index + 1, seq_no: index + 1 }));
describe("conversation projection", () => {
  it("counts exceptions when every completed-run step failed", () => {
    const process = runProcess("r", "检查", [{ ...call, runId: "r", turn: 1, name: "query_telemetry", state: "error" }], [], "completed");
    expect(processLabel(process)).toBe("已完成 0/1 步分析（1 项异常）· 查看过程");
    process.steps[0].status = "done";
    expect(processLabel(process)).toBe("已完成 1 步分析 · 查看过程");
  });
  it.each([
    ["query_timeout", "数据查询超时，可尝试缩短时间窗"], ["evidence_mismatch", "证据核验未通过"],
    ["window_row_limit", "时间窗数据量过大，请缩短时段"], ["read_error", "遥测数据读取异常"],
    ["invalid_cursor", "分页游标失效，需重新查询"], ["stale_cursor", "分页游标失效，需重新查询"],
  ])("uses receipt status %s from history and SSE", (status, expected) => {
    expect(toolErrorText("tool_reported_error", "truncated", { status })).toBe(expected);
    expect(toolErrorText("tool_reported_error", JSON.stringify({ status }))).toBe(expected);
  });
  it("pairs shuffled receipts by sequence and ID without moving interruptions after later answers", () => {
    const items = ordered([
      { role: "user", content: "先检查" },
      { tool_calls_json: [{ ...call, name: "query_telemetry" }] },
      { role: "tool_result", tool_call_id: "same" },
      { run_id: "next", role: "user", content: "再检查" },
      { run_id: "next", content: "完成" },
    ]);
    items[2].seq_no = items[1].seq_no;
    const view = conversationView([...items].reverse());
    expect(view.processes[0].tools[0].state).toBe("success");
    expect(view.timeline.map((item) => item.message?.content ?? item.interrupted?.status)).toEqual([
      "先检查", "interrupted", "再检查", "完成",
    ]);
  });
  it("merges failed retries into a successful step, retaining receipts and translating errors", () => {
    const tools = [
      { ...call, turn: 1, name: "query_telemetry", state: "error" as const, error_code: "invalid_arguments" },
      { ...call, turn: 2, name: "query_telemetry", state: "error" as const, error_code: "timeout" },
      { ...call, turn: 3, name: "query_telemetry", state: "success" as const },
      { ...call, turn: 4, state: "success" as const },
    ];
    const result = runProcess("r", "检查", tools.map((tool) => ({ ...tool, runId: "r" })), [], "completed");
    expect(result.steps).toHaveLength(1);
    expect(result.steps[0].status).toBe("done");
    expect(result.tools).toHaveLength(3);
    expect(toolErrorText("TIMEOUT")).toBe("查询超时");
    expect(toolErrorText("tool_reported_error")).toBe("工具执行未完成");
    const pending = { goal: "检查", steps: [{ id: "1", title: "收尾", status: "in_progress" as const }] };
    expect(runProcess("r", "", [], [], "completed", pending).steps[0].status).toBe("done");
    expect(pending.steps[0].status).toBe("in_progress");
  });
  it("keeps users and only the last final answer in each run, separates narration and system content", () => {
    const messages = ordered([
      { role: "system", content: "系统提示" }, { role: "user", content: "第一问" },
      { content: "先查工具", tool_calls_json: [call] },
      { role: "tool_result", tool_call_id: "same", details_json: plan },
      { content: "草稿" }, { content: "最终结论" },
      { run_id: "r2", role: "user", content: "第二问" }, { run_id: "r2", content: "简短回答" },
    ]);
    const snapshot = JSON.stringify(messages);
    const view = conversationView(messages);
    expect(view.messages.map((item) => item.message.content)).toEqual(["第一问", "最终结论", "第二问", "简短回答"]);
    expect(view.processes[0]).toMatchObject({ goal: plan.goal, steps: plan.steps, notes: ["先查工具"], status: "completed" });
    expect(view.processes[0].durationMs).toBeUndefined();
    expect(JSON.stringify(messages)).toBe(snapshot);
  });
  it("uses latest successful receipts with reused IDs; ignores failed, malformed and foreign-run plans", () => {
    const view = conversationView(ordered([
      { tool_calls_json: [call] }, { role: "tool_result", tool_call_id: "same", content: JSON.stringify(plan) },
      { tool_calls_json: [call] }, { role: "tool_result", tool_call_id: "same", details_json: { ...plan, goal: "最新规划" } },
      { tool_calls_json: [call] }, { role: "tool_result", tool_call_id: "same", is_error: true, details_json: { ...plan, goal: "失败规划" } },
      { tool_calls_json: [call] }, { role: "tool_result", tool_call_id: "same", content: '{"status":' },
      { run_id: "foreign", role: "tool_result", tool_call_id: "same", details_json: { ...plan, goal: "其他运行" } },
    ]));
    expect(view.processes[0].goal).toBe("最新规划");
    expect(view.processes[0].tools).toEqual([]);
    expect(view.processes[0].status).toBe("interrupted");
    expect(view.messages).toEqual([]);
  });
  it("falls back to tool steps, pairs parallel receipts and leaves missing results pending", () => {
    const view = conversationView(ordered([
      { tool_calls_json: [{ ...call, name: "query_telemetry" }, { ...call, id: "b", name: "search_manual" }, { ...call, id: "c", name: "load_skill" }] },
      { role: "tool_result", tool_call_id: "b", is_error: true, error_code: "TIMEOUT" },
      { role: "tool_result", tool_call_id: "same" },
    ]));
    expect(view.processes[0].steps.map((step) => [step.title, step.status])).toEqual([
      ["查询遥测采样点", "done"], ["检索技术手册片段", "failed"], ["加载诊断技能", "pending"],
    ]);
  });
  it("groups legacy null IDs by question and preserves continuation runs", () => {
    const view = conversationView(ordered([
      { run_id: null, role: "user", content: "旧问一" }, { run_id: null, content: "旧答一" },
      { run_id: null, role: "user", content: "旧问二" }, { run_id: null, content: "旧答二" },
      { run_id: "continue", content: "续答" },
    ]));
    expect(view.processes.map((item) => item.goal)).toEqual(["旧问一", "旧问二", "旧问二"]);
    expect(new Set(view.processes.map((item) => item.runId)).size).toBe(3);
    expect(view.messages).toHaveLength(5);
  });
  it("does not promote a draft before an interrupted tool turn to final", () => {
    const view = conversationView(ordered([{ content: "未完成草稿" }, { content: "重试", tool_calls_json: [call] }]));
    expect(view.messages).toHaveLength(0);
    expect(view.processes[0].status).toBe("interrupted");
  });
  it.each([null, {}, { ...plan, steps: [] }, { ...plan, steps: [null] },
    { ...plan, steps: [{ ...plan.steps[0], status: "invented" }] }, { ...plan, steps: [plan.steps[0], plan.steps[0]] }])("rejects invalid plan %#", (value) => {
    expect(readPlan(value)).toBeUndefined();
  });
});
describe("device display isolation", () => {
  it("uses registry labels, falls back for older data and hides unknown raw identifiers", () => {
    expect(deviceDisplayName(null)).toBe("");
    expect(deviceDisplayName("sim_f30002_overvoltage")).toBe("3# 变频电机");
    expect(deviceDisplayName("sim_unknown")).toBe("未识别设备");
    expect(deviceDisplayName("sim_normal", [{ table_name: "sim_normal", display_name: "一号设备" } as Source])).toBe("一号设备");
    expect(deviceDisplayName("SIM_NORMAL")).toBe("1# 变频电机");
    expect(deviceDisplayName("SIM_NORMAL", [{ table_name: "sim_normal", display_name: "一号设备" } as Source])).toBe("一号设备");
    expect(deviceDisplayName("sim_normal", [{ table_name: "SIM_NORMAL", display_name: "一号设备" } as Source])).toBe("一号设备");
    expect(displayDeviceText("sim_normal / sim_f07900_blocked / sim_f07011_overtemp / sim_secret")).toBe("1# 变频电机 / 2# 变频电机 / 4# 变频电机 / 未识别设备");
  });
});

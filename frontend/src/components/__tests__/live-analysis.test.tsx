import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { SessionDetail } from "../../api/types";
import { diagnosis, message } from "../../test/fixtures";
import LiveAnalysisPanel, { type LiveAnalysisPanelProps } from "../LiveAnalysisPanel";
import SessionContext from "../SessionContext";
import Markdown from "../Markdown";
import ToolCallTimeline from "../ToolCallTimeline";

vi.mock("../TraceWaterfallPanel", () => ({ default: () => <p>Trace 测试内容</p> }));
const session: SessionDetail = {
  id: "s", title: "测试会话", default_source: null, default_window_mode: "last_seconds",
  default_last_seconds: 3600, default_start_ms: null, default_end_ms: null, manual_scope: "all",
  model_name: null, message_count: 0, total_tokens: 0, last_message_at: null, created_at: "", updated_at: "",
  messages: [], diagnosis_records: [],
};
const props: LiveAnalysisPanelProps = { session, tools: [], running: false, recordId: "",
  onRecordChange: vi.fn(), onCitation: vi.fn(), onWaveform: vi.fn(), revision: 0 };
const health = {
  table_name: "sim_normal", requested_range: { start_beijing: "2026-12-01 08:00", end_beijing: "2026-12-01 09:00" },
  status_breakdown: { RUNNING: { duration_ratio: 0.8 }, STOPPED: { duration_ratio: 0.2 } },
  fault_summary: { new_trigger_count: 0 },
  signal_stats: { other: { latest: 3 }, dc_voltage: { latest: 540, min: 500, max: 600, unit: "V" } },
};
describe("live analysis inspector", () => {
  it("shows a deliberate empty state only when there is no activity or evidence", () => {
    const view = render(<LiveAnalysisPanel {...props} />);
    expect(screen.getByText("等待分析线索")).toBeInTheDocument();
    view.rerender(<LiveAnalysisPanel {...props} running />);
    expect(screen.queryByText("等待分析线索")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("正在等待工具调用");
  });
  it("projects live health, preserves unknown values, prioritizes signals and opens waveforms", () => {
    const onWaveform = vi.fn();
    render(<LiveAnalysisPanel {...props} onWaveform={onWaveform} tools={[{
      id: "h", runId: "r", turn: 1, name: "summarize_device_health", arguments: '{"table_name":"sim_normal"}',
      state: "success", duration_ms: 42, summary: JSON.stringify(health),
    }]} />);
    const card = screen.getByRole("region", { name: "设备健康快照" });
    expect(within(card).getByText("80.0%")).toBeInTheDocument();
    expect(within(card).getByText("新故障 0")).not.toHaveClass("red");
    expect(within(card).getByText("新告警 —")).not.toHaveClass("amber");
    expect(card.querySelector(".signal-stats code")).toHaveTextContent("dc_voltage");
    expect(card).toHaveTextContent("北京时间");
    fireEvent.click(screen.getByRole("button", { name: "查看波形" }));
    expect(onWaveform).toHaveBeenCalledOnce();
    expect(screen.getByText("42 ms")).toBeInTheDocument();
  });
  it.each([0, null, 2])("uses semantic color only for positive trigger counts (%s)", (count) => {
    const range = "[2026-12-01T10:35:26.395+08:00, 2026-12-01T11:35:26.395+08:00)";
    render(<LiveAnalysisPanel {...props} tools={[{ id: "h", runId: "r", turn: 1, name: "summarize_device_health",
      arguments: "{}", state: "success", summary: JSON.stringify({ ...health, requested_range_beijing: range,
        fault_summary: { new_trigger_count: count }, alarm_summary: { new_trigger_count: count } }) }]} />);
    for (const [label, tone] of [["新故障", "red"], ["新告警", "amber"]]) {
      const badge = screen.getByText(`${label} ${count ?? "—"}`);
      expect(badge.classList.contains(tone)).toBe(count !== null && count > 0);
    }
    expect(screen.getByTitle(range)).toHaveTextContent("2026-12-01 10:35:26 ~ 11:35:26");
  });
  it("uses persisted receipts for events and complete manual citations", () => {
    const onCitation = vi.fn();
    const messages = [
      message({ tool_calls_json: [
        { id: "e", name: "find_code_events", arguments: '{"code_field":"fault_code"}' },
        { id: "m", name: "search_manual", arguments: "{}" },
      ] }),
      message({ id: 2, role: "tool_result", tool_call_id: "e", details_json: { event_count: 3, new_trigger_count: 1,
        latest_trigger: { code: "F30002", time_beijing: "2026-12-01 08:50" } } }),
      message({ id: 3, role: "tool_result", tool_call_id: "m", details_json: { hits: [
        { code: "F30002", document_number: "DOC", edition: "2026", pdf_page: 7, excerpt: "检查直流母线" },
        { code: "A01000", document_number: "INCOMPLETE", pdf_page: 2, excerpt: "缺少版次" },
      ] } }),
    ];
    render(<LiveAnalysisPanel {...props} session={{ ...session, messages }} onCitation={onCitation} />);
    expect(screen.getByRole("region", { name: "事件检索快照" })).toHaveTextContent("确认新触发 1 次 · 总事件 3");
    fireEvent.click(screen.getByRole("button", { name: "[DOC · P7]" }));
    expect(onCitation).toHaveBeenCalledWith("DOC", "2026", 7);
    expect(screen.queryByRole("button", { name: /INCOMPLETE/ })).not.toBeInTheDocument();
    expect(document.querySelector(".trace-disclosure")).not.toHaveAttribute("open");
  });
  it("puts archives first and supports record selection without suppressing live steps", () => {
    const onRecordChange = vi.fn();
    render(<LiveAnalysisPanel {...props} session={{ ...session, diagnosis_records: [diagnosis] }}
      liveRecord={{ ...diagnosis, id: "second", title: "第二份报告" }} diagnosis={diagnosis} recordId={diagnosis.id}
      onRecordChange={onRecordChange} running />);
    expect(document.querySelector(".live-analysis > section")).toHaveAttribute("aria-label", "正式归档诊断证据");
    fireEvent.click(screen.getByRole("combobox", { name: "选择诊断记录" }));
    fireEvent.click(screen.getByRole("option", { name: "第二份报告" }));
    expect(onRecordChange).toHaveBeenCalledWith("second");
    expect(screen.getByRole("region", { name: "实时执行步骤" })).toBeInTheDocument();
  });
  it("keeps a truncated SSE receipt useful as a step without fabricating a snapshot", () => {
    render(<LiveAnalysisPanel {...props} tools={[{ id: "h", runId: "r", turn: 1, name: "summarize_device_health",
      arguments: '{"table_name":"sim_normal"}', state: "error", summary: '{"status_breakdown":', error_code: "TIMEOUT" }]} />);
    expect(screen.queryByRole("region", { name: "设备健康快照" })).not.toBeInTheDocument();
    expect(screen.getByText("TIMEOUT")).toBeInTheDocument();
    expect(screen.getByText("设备: sim_normal")).toBeInTheDocument();
  });
});
describe("context pill bar", () => {
  const sources = [{ table_name: "sim_f30002_overvoltage", description: "旧故障剧透", profile_version: "v1",
    device_id: "DEV-03", display_name: "3# 变频电机", model_series: "SINAMICS G120" }];
  it("shows only the target device and saves the internal identifier without exposing it", () => {
    const onChange = vi.fn();
    render(<SessionContext session={session} sources={sources} disabled={false} onChange={onChange} />);
    expect(screen.getByText("自动识别设备")).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(1);
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "目标设备" }));
    expect(document.body).not.toHaveTextContent("sim_");
    expect(document.body).not.toHaveTextContent("旧故障剧透");
    fireEvent.click(screen.getByRole("button", { name: /3# 变频电机/ }));
    expect(onChange).toHaveBeenLastCalledWith({ default_source: "sim_f30002_overvoltage" });
    expect(screen.queryByRole("button", { name: "时间窗口" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "手册检索范围" })).not.toBeInTheDocument();
  });
  it("clears an explicit device without changing legacy window or manual scope", () => {
    const onChange = vi.fn();
    render(<SessionContext session={{ ...session, default_source: sources[0].table_name }} sources={sources} disabled={false} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "目标设备" }));
    fireEvent.click(screen.getByRole("button", { name: "由问题自动识别" }));
    expect(onChange).toHaveBeenCalledWith({ default_source: null });
  });
  it("closes the device chooser and prevents changes while running", () => {
    const onChange = vi.fn();
    const view = render(<SessionContext session={session} sources={sources} disabled={false} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "目标设备" }));
    view.rerender(<SessionContext session={session} sources={sources} disabled onChange={onChange} />);
    expect(screen.getByRole("button", { name: "目标设备" })).toBeDisabled();
    expect(screen.queryByText("DEV-03 · SINAMICS G120")).not.toBeInTheDocument();
  });
});
it("renders reference badges only in inline code and keeps table headers intact", () => {
  const ref = "sim_normal/g120_sim_v1/point/123";
  const { container } = render(<Markdown>{`\`${ref}\`\n\n\`\`\`\n${ref}\n\`\`\`\n\n| fault_code | alarm_code |\n| --- | --- |\n| F30002 | A01000 |`}</Markdown>);
  expect(screen.getAllByRole("button", { name: `复制引用 ${ref.replace("sim_normal", "1# 变频电机")}` })).toHaveLength(1);
  expect(container.querySelector("pre code")).toHaveTextContent(ref.replace("sim_normal", "1# 变频电机"));
  expect(container.querySelector("pre button")).toBeNull();
  expect(screen.getByRole("region", { name: "数据表格" })).toContainElement(screen.getByRole("table"));
});
it("collapses tool steps while retaining details and toggles the group accessibly", () => {
  render(<ToolCallTimeline tools={[{ id: "x", runId: "r", turn: 1, name: "query_telemetry", arguments: "{}",
    state: "success", duration_ms: 1200, summary: "完成采样" }]} />);
  const toggle = screen.getByRole("button", { name: /已完成 1 步检查/ });
  expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(screen.getByText("完成采样")).toBeInTheDocument();
  fireEvent.click(toggle);
  expect(toggle).toHaveAttribute("aria-expanded", "true");
  expect(screen.getByText("查询遥测采样点")).toBeInTheDocument();
});

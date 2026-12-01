import { describe, expect, it } from "vitest";
import { toolDisplayName } from "../liveEvidence";

describe("tool display names", () => {
  it("labels current tools and preserves unknown tool names", () => {
    expect(toolDisplayName("update_plan")).toBe("更新分析规划");
    expect(toolDisplayName("query_telemetry")).toBe("查询遥测采样点");
    expect(toolDisplayName("future_tool")).toBe("future_tool");
    expect(toolDisplayName("toString")).toBe("toString");
  });
});

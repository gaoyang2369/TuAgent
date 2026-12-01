import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import DiagnosisEvidencePanel from "../DiagnosisEvidencePanel";
import { diagnosis } from "../../test/fixtures";
describe("diagnosis evidence", () => {
  it("renders verified claims and links the exact document, edition and physical PDF page", () => {
    const navigate = vi.fn();
    render(
      <DiagnosisEvidencePanel diagnosis={diagnosis} onCitation={navigate} />,
    );
    expect(screen.getByText("3# 变频电机")).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("sim_f30002_overvoltage");
    expect(screen.getByText("覆盖率 100%")).toBeInTheDocument();
    expect(screen.getByText("850 V")).toBeInTheDocument();
    expect(
      screen.getByText("The DC link voltage is too high."),
    ).toBeInTheDocument();
    expect(screen.getByText("核实制动电阻")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "[A5E03379753 · P317]" }),
    );
    expect(navigate).toHaveBeenCalledWith("A5E03379753", "04/2018", 317);
    fireEvent.click(screen.getByRole("button", { name: "Markdown" }));
    expect(screen.getByRole("heading", { name: "诊断报告" })).toBeInTheDocument();
  });
  it("provides an intentional empty state", () => {
    render(<DiagnosisEvidencePanel onCitation={() => {}} />);
    expect(screen.getByText("等待诊断证据")).toBeInTheDocument();
  });
});

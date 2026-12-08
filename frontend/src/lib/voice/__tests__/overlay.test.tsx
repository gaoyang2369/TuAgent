import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import VoiceOverlay from "../../../components/VoiceOverlay";
import { VoiceAssistant, type VoiceState } from "../assistant";

it("keeps idle pages unobstructed and exposes controls for every active phase", () => {
  const assistant = new VoiceAssistant(vi.fn(), () => ({ question: vi.fn() }));
  const draw = (state: VoiceState) => <VoiceOverlay assistant={assistant}
    view={{ ...assistant.view, state, level: 0.6, wakePulse: 1, caption: "查电压" }} />;
  const { rerender } = render(draw("OFF"));
  for (const state of ["OFF", "STANDBY"] as const) {
    rerender(draw(state)); expect(screen.queryByRole("region")).toBeNull();
  }
  for (const state of ["LISTENING", "RECOGNIZING", "THINKING", "RECOGNIZING_STOP", "SPEAKING", "FOLLOW_UP"] as const) {
    rerender(draw(state));
    const island = screen.getByRole("region", { name: "语音助手" });
    expect(island).toHaveTextContent("查电压");
    expect(island.querySelectorAll(".voice-wave i")).toHaveLength(5);
    if (state === "LISTENING") {
      const finish = vi.spyOn(assistant, "finishRecording");
      fireEvent.click(screen.getByRole("button", { name: "结束收音并发送" })); expect(finish).toHaveBeenCalled();
    } else if (state === "SPEAKING") {
      const stop = vi.spyOn(assistant, "stopSpeaking");
      fireEvent.click(screen.getByRole("button", { name: "停止播报" })); expect(stop).toHaveBeenCalled();
    } else if (state === "FOLLOW_UP") {
      const end = vi.spyOn(assistant, "cancelRecording");
      fireEvent.click(screen.getByRole("button", { name: "结束追问" })); expect(end).toHaveBeenCalled();
    }
  }
});

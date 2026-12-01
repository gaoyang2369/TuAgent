import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import AnswerActions from "../AnswerActions";
import type { Source } from "../../api/types";
const content = '# 运行报告\n\n```chart\n{"type":"line","title":"电压","xAxis":["10:00"],"series":[{"name":"电压","data":[562.43]}]}\n```\n[A5E33839529 · P905]';
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });
it("falls back to selection copy on HTTP and uses registry device names", async () => {
  vi.stubGlobal("navigator", {});
  const copy = vi.fn(() => {
    expect((document.activeElement as HTMLTextAreaElement).value).toBe("# 压缩机组报告");
    return true;
  });
  Object.defineProperty(document, "execCommand", { configurable: true, value: copy });
  try {
    render(<AnswerActions content="# sim_normal报告" sources={[{ table_name: "sim_normal", display_name: "压缩机组" } as Source]} />);
    const button = screen.getByRole("button", { name: "复制回答" });
    button.focus(); fireEvent.click(button);
    expect(await screen.findByRole("button", { name: "已复制" })).toBeVisible();
    expect(copy).toHaveBeenCalledWith("copy");
    expect(button).toHaveFocus();
    expect(document.querySelector("textarea")).toBeNull();
  } finally { Reflect.deleteProperty(document, "execCommand"); }
});
it("copies the complete original Markdown and gives visible feedback for 1.5 seconds", async () => {
  vi.useFakeTimers();
  const writeText = vi.fn().mockResolvedValue(undefined);
  vi.stubGlobal("navigator", { clipboard: { writeText } });
  render(<AnswerActions content={content} />);
  await act(async () => fireEvent.click(screen.getByRole("button", { name: "复制回答" })));
  expect(writeText).toHaveBeenCalledWith(content);
  expect(screen.getByRole("button", { name: "已复制" })).toBeVisible();
  act(() => vi.advanceTimersByTime(1499));
  expect(screen.getByRole("button", { name: "已复制" })).toBeVisible();
  act(() => vi.advanceTimersByTime(1));
  expect(screen.getByRole("button", { name: "复制回答" })).toBeVisible();
});
it("offers an honest failure message when clipboard permission is denied", async () => {
  vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
  render(<AnswerActions content={content} />);
  fireEvent.click(screen.getByRole("button", { name: "复制回答" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("复制失败");
  expect(screen.queryByText("已复制")).not.toBeInTheDocument();
});
it("downloads displayed Markdown with registry aliases, preserving chart values/citations and releasing its URL", async () => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  const createObjectURL = vi.fn<(blob: Blob) => string>(() => "blob:answer"), revokeObjectURL = vi.fn();
  vi.stubGlobal("URL", { createObjectURL, revokeObjectURL });
  let anchor!: { download: string; href: string };
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { anchor = { download: this.download, href: this.href }; });
  render(<AnswerActions content={content + "\n\nsim_normal"} sources={[{ table_name: "sim_normal", display_name: "压缩机组" } as Source]} />);
  fireEvent.click(screen.getByRole("button", { name: "导出 Markdown" }));
  expect(anchor.download).toMatch(/^TuAgent-\d{4}-\d{2}-\d{2}-运行报告\.md$/);
  expect(anchor.href).toBe("blob:answer");
  const blob = createObjectURL.mock.calls[0][0] as unknown as Blob;
  expect(blob.type).toBe("text/markdown;charset=utf-8");
  const reader = new FileReader();
  const result = new Promise((resolve) => { reader.onload = () => resolve(reader.result); });
  reader.readAsText(blob);
  expect(await result).toBe(content + "\n\n压缩机组");
  act(() => vi.advanceTimersByTime(1000));
  expect(revokeObjectURL).toHaveBeenCalledWith("blob:answer");
});
it("reports export errors without breaking the answer", async () => {
  vi.stubGlobal("URL", { createObjectURL: () => { throw new Error("unavailable"); } });
  render(<AnswerActions content={content} />);
  fireEvent.click(screen.getByRole("button", { name: "导出 Markdown" }));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("导出失败"));
});

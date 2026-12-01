import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import Markdown from "../Markdown";
import { useEffect } from "react";
const lifecycle = vi.hoisted(() => ({ mount: vi.fn(), unmount: vi.fn() }));
vi.mock("../Chart", () => ({ default: function MockChart({ label }: { label: string }) {
  useEffect(() => { lifecycle.mount(); return () => lifecycle.unmount(); }, []);
  return <div role="img" aria-label={label} />;
} }));
it("highlights fault codes without altering code blocks or enabling raw HTML", () => {
  const { container } = render(
    <Markdown>
      {
        "检查 F30002 与 **A01000**。\n\n```text\nF30002\n```\n\n<script>alert(1)</script>\n\n| 信号 | 值 |\n| --- | --- |\n| 电压 | 850 |"
      }
    </Markdown>,
  );
  expect(container.querySelector("strong")).toHaveTextContent("F30002");
  expect(container.querySelector("pre code")?.textContent).toBe("F30002\n");
  expect(container.querySelector("script")).toBeNull();
  expect(screen.getByRole("table")).toBeInTheDocument();
});

it.each(["> ", "  "])("recognizes closed indented/quoted fences with info strings (%s)", (prefix) => {
  const raw = '{"type":"donut","title":"状态","items":[{"name":"运行","value":1}]}';
  render(<Markdown isStreaming>{["``` chart title=状态", raw, "```"].map((line) => prefix + line).join("\n")}</Markdown>);
  expect(screen.getByRole("img", { name: "状态" })).toBeInTheDocument();
});
it.each(["p", "P", "p.", "P."])("opens case-insensitive dotted page citations (%s)", (marker) => {
  const onCitation = vi.fn();
  render(<Markdown onCitation={onCitation}>{`[DOC-01 · ${marker} 12]`}</Markdown>);
  fireEvent.click(screen.getByRole("button"));
  expect(onCitation).toHaveBeenCalledWith("DOC-01", "", 12);
});

it("keeps open chart fences as skeletons even after JSON completes, then renders a figure outside pre", () => {
  const code = '```chart\n{"type":"donut","title":"状态分布","items":[{"name":"运行","value":60,"unit":"min"}]}';
  const { rerender, container } = render(<Markdown isStreaming>{code}</Markdown>);
  expect(screen.getByRole("status")).toHaveTextContent("正在生成交互图表…");
  expect(container).not.toHaveTextContent('"items"');
  rerender(<Markdown isStreaming>{`${code}\n\x60\x60\x60`}</Markdown>);
  expect(screen.getByRole("img", { name: "状态分布" })).toBeInTheDocument();
  expect(container.querySelector("pre figure")).toBeNull();
  rerender(<Markdown>{'```chart\n{"type":'}</Markdown>);
  expect(screen.getByRole("status")).toHaveTextContent("图表数据格式不完整");
});

it("supports tilde chart fences while leaving ordinary JSON code blocks intact", () => {
  const raw = '{"type":"donut","title":"状态分布","items":[{"name":"运行","value":1}]}';
  const { container } = render(<Markdown isStreaming>{`~~~chart\n${raw}\n~~~\n\n\x60\x60\x60json\n${raw}\n\x60\x60\x60`}</Markdown>);
  expect(screen.getByRole("img", { name: "状态分布" })).toBeInTheDocument();
  expect(container.querySelector("pre code.language-json")).toHaveTextContent(raw);
});

it("preserves completed chart instances while later answer tokens stream and when streaming ends", () => {
  lifecycle.mount.mockClear(); lifecycle.unmount.mockClear();
  const block = '```chart\n{"type":"donut","title":"状态分布","items":[{"name":"运行","value":1}]}\n```';
  const { rerender } = render(<Markdown isStreaming>{block}</Markdown>);
  rerender(<Markdown isStreaming>{`${block}\n\n正在追加结论`}</Markdown>);
  rerender(<Markdown>{`${block}\n\n结论已完成。`}</Markdown>);
  expect(lifecycle.mount).toHaveBeenCalledTimes(1);
  expect(lifecycle.unmount).not.toHaveBeenCalled();
});

it("opens inline page citations and authenticated PDF links through the preview callback", () => {
  const onCitation = vi.fn();
  render(<Markdown onCitation={onCitation}>{"参见 **[A5E33839529 · P905]**，或 [原文页](/api/v1/manuals/manual-1/file#page=7)。[外部参考](https://example.com/manual)"}</Markdown>);
  fireEvent.click(screen.getByRole("button", { name: "[A5E33839529 · P905]" }));
  expect(onCitation).toHaveBeenLastCalledWith("A5E33839529", "", 905);
  fireEvent.click(screen.getByRole("button", { name: "原文页" }));
  expect(onCitation).toHaveBeenLastCalledWith("", "", 7, "manual-1");
  expect(screen.getByRole("link", { name: "外部参考" })).toHaveAttribute("rel", "noopener noreferrer");
});
it("hides legacy table names in prose, strong text and code while keeping references copyable", () => {
  const { container } = render(<Markdown>{"sim_normal **sim_f07900_blocked** `sim_f07011_overtemp`\n\n`sim_normal/g120_sim_v1/point/1`"}</Markdown>);
  expect(container).toHaveTextContent("1# 变频电机");
  expect(container).toHaveTextContent("2# 变频电机");
  expect(container).toHaveTextContent("4# 变频电机");
  expect(container).not.toHaveTextContent("sim_normal");
  expect(screen.getByRole("button")).toHaveAttribute("title", "1# 变频电机/g120_sim_v1/point/1");
});

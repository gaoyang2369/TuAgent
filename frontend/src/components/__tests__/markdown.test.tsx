import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import Markdown from "../Markdown";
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

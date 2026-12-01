import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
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

import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode, useState } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ActionMenu, CommandPalette, EvidenceReference, Popover, ProseTable, ResizablePane, Select } from "..";

afterEach(() => { localStorage.clear(); vi.unstubAllGlobals(); });
const options = [
  { value: "a", label: "设备 A", description: "正常设备" },
  { value: "b", label: "设备 B", disabled: true },
  { value: "c", label: "设备 C" },
];
function Selector() {
  const [value, setValue] = useState("");
  return <Select aria-label="设备源" options={options} value={value} onChange={setValue} placeholder="选择设备" />;
}
describe("UI v2 primitives", () => {
  it("ignores stale StrictMode close events but synchronizes an external dialog.close()", async () => {
    const prototype = HTMLDialogElement.prototype;
    const originals = Object.getOwnPropertyDescriptors(prototype);
    const change = vi.fn();
    // jsdom lacks dialog methods. Native close queues its event after clearing open.
    const showModal = vi.fn(function (this: HTMLDialogElement) { this.open = true; });
    const close = vi.fn(function (this: HTMLDialogElement) {
      if (!this.open) return;
      this.open = false;
      setTimeout(() => this.dispatchEvent(new Event("close")), 0);
    });
    Object.defineProperties(prototype, {
      showModal: { configurable: true, value: showModal },
      close: { configurable: true, value: close },
    });
    function Palette() {
      const [open, setOpen] = useState(false);
      return <CommandPalette open={open} onOpenChange={(next) => { change(next); setOpen(next); }}
        items={[{ id: "workspace", label: "诊断工作台", onSelect: vi.fn() }]} />;
    }
    vi.useFakeTimers();
    const view = render(<StrictMode><Palette /></StrictMode>);
    try {
      fireEvent.keyDown(document, { key: "k", ctrlKey: true });
      const dialog = screen.getByRole("dialog", { name: "快捷命令" }) as HTMLDialogElement;
      expect(showModal).toHaveBeenCalledTimes(2);
      expect(close).toHaveBeenCalledOnce();
      await act(async () => { await vi.runAllTimersAsync(); });
      expect(dialog).toBeInTheDocument();
      expect(dialog.open).toBe(true);
      expect(change).not.toHaveBeenCalledWith(false);
      const input = screen.getByRole("combobox", { name: "搜索命令或会话" });
      expect(input).toBeEnabled();
      expect(input).toHaveFocus();
      fireEvent.change(input, { target: { value: "工作台" } });
      expect(input).toHaveValue("工作台");
      expect(screen.getByRole("option", { name: "诊断工作台" })).toBeInTheDocument();

      dialog.close();
      await act(async () => { await vi.runAllTimersAsync(); });
      expect(change.mock.calls.filter(([open]) => open === false)).toEqual([[false]]);
      expect(dialog.open).toBe(false);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(close).toHaveBeenCalledTimes(2);
    } finally {
      view.unmount();
      vi.clearAllTimers();
      vi.useRealTimers();
      for (const name of ["showModal", "close"]) {
        if (originals[name]) Object.defineProperty(prototype, name, originals[name]);
        else Reflect.deleteProperty(prototype, name);
      }
    }
  });
  it("mounts Popover inside its anchor dialog and Escape only dismisses the popover", () => {
    render(<dialog open aria-label="上传手册"><Popover trigger={(props) => <button {...props}>范围</button>}>
      <span>浮层内容</span></Popover></dialog>);
    fireEvent.click(screen.getByRole("button", { name: "范围" }));
    expect(screen.getByRole("dialog")).toContainElement(screen.getByText("浮层内容"));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("浮层内容")).not.toBeInTheDocument();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });
  it("mounts Select options in a dialog and submits the selected hidden form value", () => {
    function UploadForm() {
      const [value, setValue] = useState("a");
      return <dialog open><form aria-label="上传">
        <Select name="scope" className="scope-select" aria-label="作用域" value={value} onChange={setValue} options={options} />
      </form></dialog>;
    }
    render(<UploadForm />);
    const trigger = screen.getByRole("combobox");
    expect(trigger).toHaveClass("scope-select");
    fireEvent.click(trigger);
    expect(screen.getByRole("dialog")).toContainElement(screen.getByRole("listbox"));
    fireEvent.click(screen.getByRole("option", { name: "设备 C" }));
    expect(new FormData(screen.getByRole("form") as HTMLFormElement).get("scope")).toBe("c");
    expect(screen.getByRole("form").querySelector('input[name="scope"]')).toHaveAttribute("type", "hidden");
  });
  it("omits disabled Select hidden fields from FormData", () => {
    render(<form aria-label="上传"><Select name="scope" aria-label="作用域" disabled value="a" onChange={vi.fn()} options={options} /></form>);
    expect(new FormData(screen.getByRole("form") as HTMLFormElement).has("scope")).toBe(false);
  });
  it("keeps the active ActionMenu item focused across parent rerenders", () => {
    const items = [{ label: "重命名", onSelect: vi.fn() }, { label: "归档", onSelect: vi.fn() }];
    const view = render(<ActionMenu items={items} />);
    fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
    fireEvent.keyDown(screen.getByRole("menu"), { key: "ArrowDown" });
    expect(screen.getByRole("menuitem", { name: "归档" })).toHaveFocus();
    view.rerender(<ActionMenu items={[...items]} />);
    expect(screen.getByRole("menuitem", { name: "归档" })).toHaveFocus();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
    expect(screen.getByRole("menuitem", { name: "重命名" })).toHaveFocus();
  });
  it("selects enabled options by pointer with accessible combobox/listbox roles", () => {
    render(<Selector />);
    const trigger = screen.getByRole("combobox", { name: "设备源" });
    fireEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("listbox")).toHaveAttribute("id", trigger.getAttribute("aria-controls"));
    fireEvent.click(screen.getByRole("option", { name: "设备 B" }));
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("option", { name: "设备 C" }));
    expect(trigger).toHaveTextContent("设备 C");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
  it("navigates with arrows, skips disabled options, commits with Enter and closes with Escape", () => {
    render(<Selector />);
    const trigger = screen.getByRole("combobox");
    trigger.focus();
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    const active = document.getElementById(trigger.getAttribute("aria-activedescendant")!);
    expect(active).toHaveTextContent("设备 C");
    fireEvent.keyDown(trigger, { key: "Enter" });
    expect(trigger).toHaveTextContent("设备 C");
    fireEvent.keyDown(trigger, { key: "ArrowUp" });
    fireEvent.keyDown(trigger, { key: "ArrowUp" });
    fireEvent.keyDown(trigger, { key: "Enter" });
    expect(trigger).toHaveTextContent("设备 A");
    fireEvent.click(trigger);
    fireEvent.keyDown(trigger, { key: "Escape" });
    expect(trigger).toHaveFocus();
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });
  it("handles disabled and empty Select without committing values", () => {
    const change = vi.fn();
    const view = render(<Select aria-label="设备" disabled value="" options={options} onChange={change} size="sm" />);
    expect(screen.getByRole("combobox")).toBeDisabled();
    fireEvent.click(screen.getByRole("combobox"));
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    view.rerender(<Select aria-label="设备" value="" options={[]} onChange={change} />);
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "ArrowUp" });
    fireEvent.keyDown(screen.getByRole("combobox"), { key: "Enter" });
    expect(change).not.toHaveBeenCalled();
  });
  it("opens ActionMenu, skips disabled items and closes after callback", () => {
    const select = vi.fn(), disabled = vi.fn();
    render(<ActionMenu items={[{ label: "重命名", onSelect: select }, { type: "separator" },
      { label: "不可用", disabled: true, onSelect: disabled }, { label: "归档", danger: true, onSelect: select }]} />);
    fireEvent.click(screen.getByRole("button", { name: "更多操作" }));
    expect(screen.getByRole("menuitem", { name: "重命名" })).toHaveFocus();
    fireEvent.click(screen.getByRole("menuitem", { name: "不可用" }));
    expect(disabled).not.toHaveBeenCalled();
    fireEvent.keyDown(screen.getByRole("menu"), { key: "ArrowDown" });
    expect(screen.getByRole("menuitem", { name: "归档" })).toHaveFocus();
    fireEvent.click(screen.getByRole("menuitem", { name: "归档" }));
    expect(select).toHaveBeenCalledOnce();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "更多操作" })).toHaveFocus();
  });
  it("closes uncontrolled Popover on outside pointer and Escape but keeps internal clicks open", () => {
    render(<Popover trigger={(props) => <button {...props}>上下文</button>}><button>内容</button></Popover>);
    const trigger = screen.getByRole("button", { name: "上下文" });
    fireEvent.click(trigger);
    fireEvent.pointerDown(screen.getByText("内容"));
    expect(screen.getByText("内容")).toBeInTheDocument();
    fireEvent.pointerDown(document.body);
    expect(screen.queryByText("内容")).not.toBeInTheDocument();
    fireEvent.click(trigger);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByText("内容")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });
  it("respects controlled Popover state and notifies without forcing it closed", () => {
    const change = vi.fn();
    const view = render(<Popover open onOpenChange={change} trigger={(props) => <button {...props}>打开</button>}>受控内容</Popover>);
    fireEvent.pointerDown(document.body);
    expect(change).toHaveBeenCalledWith(false);
    expect(screen.getByText("受控内容")).toBeInTheDocument();
    view.rerender(<Popover open={false} onOpenChange={change} trigger={(props) => <button {...props}>打开</button>}>受控内容</Popover>);
    expect(screen.queryByText("受控内容")).not.toBeInTheDocument();
  });
  it("flips Popover above a low anchor and clamps its right viewport edge", () => {
    vi.stubGlobal("innerWidth", 400);
    vi.stubGlobal("innerHeight", 300);
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockReturnValue({
      x: 370, y: 270, left: 370, right: 400, top: 270, bottom: 300, width: 30, height: 30, toJSON: () => ({}),
    });
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(180);
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(100);
    vi.spyOn(HTMLElement.prototype, "scrollHeight", "get").mockReturnValue(100);
    render(<Popover defaultOpen trigger={(props) => <button {...props}>边缘</button>}>浮层内容</Popover>);
    expect(screen.getByText("浮层内容")).toHaveStyle({ left: "212px", top: "162px" });
  });
  it("renders a semantic scrollable table and copies full reference IDs", async () => {
    const copy = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: copy } });
    const value = "sim_normal/g120_sim_v1/point/1733000000000/42";
    render(<ProseTable><thead><tr><th>fault_code</th></tr></thead><tbody><tr><td><EvidenceReference value={value} /></td></tr></tbody></ProseTable>);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "数据表格" })).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("columnheader")).toHaveTextContent("fault_code");
    const badge = screen.getByRole("button", { name: `复制引用 ${value.replace("sim_normal", "1# 变频电机")}` });
    expect(badge).toHaveAttribute("title", value.replace("sim_normal", "1# 变频电机"));
    fireEvent.click(badge);
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("已复制"));
    expect(copy).toHaveBeenCalledWith(value);
  });
  it("keeps ordinary text intact and handles clipboard rejection", async () => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
    render(<><EvidenceReference value="F30002" /><EvidenceReference value="sim/g120_sim_v1/point/1/2" /></>);
    expect(screen.getByText("F30002")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button"));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("复制失败"));
  });
  it("copies the original evidence reference on local HTTP without the Clipboard API", async () => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
    const value = "sim_normal/g120_sim_v1/point/1/2";
    const copy = vi.fn(() => {
      expect((document.activeElement as HTMLTextAreaElement).value).toBe(value);
      return true;
    });
    Object.defineProperty(document, "execCommand", { configurable: true, value: copy });
    try {
      render(<EvidenceReference value={value} />);
      fireEvent.click(screen.getByRole("button"));
      await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("已复制"));
      expect(copy).toHaveBeenCalledWith("copy");
      expect(document.querySelector("textarea")).toBeNull();
    } finally {
      Reflect.deleteProperty(document, "execCommand");
    }
  });
  it("resizes by keyboard, clamps and persists width, resets and hides accessibly", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1000);
    localStorage.setItem("pane", "500");
    const view = render(<ResizablePane storageKey="pane" right={<button>分析内容</button>}>对话</ResizablePane>);
    const handle = screen.getByRole("separator");
    expect(handle).toHaveAttribute("aria-valuenow", "500");
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(localStorage.getItem("pane")).toBe("516");
    fireEvent.keyDown(handle, { key: "End" });
    expect(handle).toHaveAttribute("aria-valuenow", "640");
    fireEvent.doubleClick(handle);
    expect(handle).toHaveAttribute("aria-valuenow", "420");
    view.rerender(<ResizablePane storageKey="pane" rightVisible={false} right={<button>分析内容</button>}>对话</ResizablePane>);
    expect(screen.queryByRole("separator")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "分析内容" })).not.toBeInTheDocument();
  });
  it("captures pointer drags, clamps at both limits and releases on cancellation", () => {
    class TestPointerEvent extends MouseEvent { readonly pointerId = 1; }
    vi.stubGlobal("PointerEvent", TestPointerEvent);
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1000);
    render(<ResizablePane right="分析">对话</ResizablePane>);
    const handle = screen.getByRole("separator");
    handle.setPointerCapture = vi.fn();
    handle.releasePointerCapture = vi.fn();
    fireEvent.pointerDown(handle, { button: 0, clientX: 580 });
    fireEvent.pointerMove(handle, { clientX: 200 });
    expect(handle).toHaveAttribute("aria-valuenow", "640");
    fireEvent.pointerMove(handle, { clientX: 900 });
    expect(handle).toHaveAttribute("aria-valuenow", "340");
    fireEvent.pointerCancel(handle);
    fireEvent.pointerMove(handle, { clientX: 300 });
    expect(handle).toHaveAttribute("aria-valuenow", "340");
  });
  it("falls back when storage is invalid or unavailable", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(1000);
    localStorage.setItem("pane", "invalid");
    const view = render(<ResizablePane storageKey="pane" right="分析">对话</ResizablePane>);
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "420");
    view.unmount();
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    render(<ResizablePane storageKey="pane" right="分析">对话</ResizablePane>);
    fireEvent.keyDown(screen.getByRole("separator"), { key: "ArrowRight" });
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "404");
  });
  it("relaxes right width constraints in a narrow container to preserve the main pane", () => {
    vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(340);
    render(<ResizablePane right="分析">对话</ResizablePane>);
    expect(screen.getByRole("separator")).toHaveAttribute("aria-valuenow", "169");
    expect(screen.getByText("对话")).toBeInTheDocument();
  });
});

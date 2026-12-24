import { test, expect, type Page } from "@playwright/test";
import { mockVoice, playTestUtterance } from "./voiceFixture";
import { accessFor, defaultOverrides, diagnosis, message, quotaDefaults, quotaFixture, tokens } from "../src/test/fixtures";
import type { Manual, ResolvedManual, SessionDetail } from "../src/api/types";

test("Stage E cancels before run_start, follows only near the bottom and aborts on route navigation", async ({ page }) => {
  const audit = await fixtures(page, false, { ...session, messages: [] });
  const aborted: string[] = [];
  await page.route("**/api/v1/runs/*/abort", (route) => {
    aborted.push(new URL(route.request().url()).pathname.split("/").at(-2)!);
    return route.fulfill({ json: { status: "aborting" } });
  });
  await page.addInitScript(() => {
    const original = window.fetch;
    const state = window as unknown as { emitLive: (event: string, data: object) => void; cancellations: number; starts: number };
    state.cancellations = 0;
    state.starts = 0;
    window.fetch = async (input, init) => {
      if (String(input).endsWith("/sessions/session-1/runs")) return new Response(new ReadableStream<Uint8Array>({
        start(controller) { state.starts++; state.emitLive = (event, data) => controller.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)); },
        cancel() { state.cancellations++; },
      }), { headers: { "Content-Type": "text/event-stream" } });
      return original(input, init);
    };
  });
  const emit = (event: string, data: object) => page.evaluate(({ event, data }) =>
    (window as unknown as { emitLive: (event: string, data: object) => void }).emitLive(event, data), { event, data });
  await page.goto("/workspace?session=session-1");
  const ask = async () => {
    await page.getByRole("textbox", { name: "诊断问题" }).fill("检查设备");
    await page.getByRole("button", { name: "开始诊断" }).click();
    await expect(page.getByRole("button", { name: "停止生成" })).toBeEnabled();
  };
  await ask();
  await page.getByRole("button", { name: "停止生成" }).click();
  await expect(page.getByRole("textbox", { name: "诊断问题" })).toBeEnabled();
  expect(await page.evaluate(() => (window as unknown as { starts: number }).starts)).toBe(1);
  expect(aborted).toEqual([]);
  await ask();
  await emit("run_start", { run_id: "scroll-run", session_id: "session-1" });
  await emit("text_delta", { run_id: "scroll-run", turn: 1, delta: "已核对设备运行数据。\n\n".repeat(100) });
  const chat = page.locator(".chat-messages");
  await expect.poll(() => chat.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThan(2);
  await chat.evaluate((el) => { el.scrollTop = 100; el.dispatchEvent(new Event("scroll")); });
  await emit("text_delta", { run_id: "scroll-run", turn: 1, delta: "更多核验结果。\n\n".repeat(10) });
  await expect.poll(() => chat.evaluate((el) => el.scrollTop)).toBe(100);
  await chat.evaluate((el) => { el.scrollTop = el.scrollHeight - el.clientHeight - 79; el.dispatchEvent(new Event("scroll")); });
  await emit("text_delta", { run_id: "scroll-run", turn: 1, delta: "最终核验结果。\n\n".repeat(10) });
  await expect.poll(() => chat.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThan(2);
  await page.getByRole("button", { name: "停止生成" }).click();
  await expect.poll(() => aborted).toEqual(["scroll-run"]);
  await expect(page.getByRole("textbox", { name: "诊断问题" })).toBeEnabled();
  await expect(chat).toContainText("最终核验结果");
  await chat.evaluate((el) => { el.scrollTop = 0; el.dispatchEvent(new Event("scroll")); });
  await ask();
  await expect.poll(() => chat.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThan(2);
  await emit("run_start", { run_id: "route-run", session_id: "session-1" });
  await page.getByRole("link", { name: "诊断报告库" }).click();
  await expect.poll(() => aborted).toEqual(["scroll-run", "route-run"]);
  await expect.poll(() => page.evaluate(() => (window as unknown as { cancellations: number }).cancellations)).toBe(3);
  expect(audit.errors).toEqual([]);
});

test("draft centers its cards and grows the composer within its height limit", async ({ page }) => {
  await fixtures(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/workspace");
  const input = page.getByRole("textbox", { name: "诊断问题" });
  await expect(input).toBeFocused();
  await expect(page.locator(".suggestions button")).toHaveCount(4);
  const card = (await page.locator(".chat-empty").boundingBox())!;
  const area = (await page.locator(".chat-messages").boundingBox())!;
  expect(Math.abs((card.y + card.height / 2) - (area.y + area.height / 2))).toBeLessThan(2);
  const short = (await input.boundingBox())!.height;
  await input.fill(Array(18).fill("设备状态").join("\n"));
  expect((await input.boundingBox())!.height).toBe(160);
  await input.fill("检查设备");
  expect((await input.boundingBox())!.height).toBe(short);
  await page.getByRole("button", { name: "展开分析规划" }).click();
  await expect(page.getByLabel("会话列表")).toHaveCount(0);
  await expect(page.getByRole("complementary", { name: "分析规划" })).toBeVisible();
});

test("Stage E opens a draft from commands and uses cancellable app confirmation dialogs", async ({ page }) => {
  const audit = await fixtures(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/workspace?session=session-1");
  await expect(page.getByRole("heading", { name: session.title })).toBeVisible();
  await page.getByRole("textbox", { name: "搜索会话" }).fill("旧筛选");
  await expect(page.getByRole("textbox", { name: "搜索会话" })).toHaveValue("旧筛选");
  await page.keyboard.press("Control+k");
  const command = page.getByRole("combobox", { name: "搜索命令或会话" });
  await command.fill("新建");
  await command.press("Enter");
  await expect(page.getByRole("textbox", { name: "搜索会话" })).toHaveValue("");
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(page.getByRole("textbox", { name: "诊断问题" })).toBeFocused();
  await page.locator(".session-item").filter({ hasText: session.title }).click();
  await page.getByRole("button", { name: session.title, exact: true }).click();
  await expect(page.getByRole("textbox", { name: "会话标题" })).toBeFocused();
  await page.getByRole("textbox", { name: "会话标题" }).fill("   ");
  await expect(page.getByRole("button", { name: "保存", exact: true })).toBeDisabled();
  await page.getByRole("textbox", { name: "会话标题" }).fill("未保存的标题");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("textbox", { name: "会话标题" })).toHaveCount(0);
  await page.getByRole("button", { name: "更多操作" }).click();
  await page.getByRole("menuitem", { name: "重置会话" }).click();
  const dialog = page.getByRole("dialog", { name: "重置会话" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button", { name: "取消", exact: true })).toBeFocused();
  await page.screenshot({ path: ".smoke/stage-e-confirm.png" });
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  expect(audit.requests.some((r) => r.path.endsWith("/reset"))).toBe(false);
  await page.getByRole("link", { name: "诊断报告库" }).click();
  await page.getByRole("button", { name: `删除 ${diagnosis.title}` }).click();
  await expect(page.getByRole("dialog", { name: "删除报告" })).toBeVisible();
  await page.getByRole("button", { name: "取消", exact: true }).click();
  expect(audit.requests.some((r) => r.method === "DELETE")).toBe(false);
  expect(audit.errors).toEqual([]);
});

test("Stage D report figures support hover, legends, responsive layout, citations and Markdown download", async ({ page, context }) => {
  const specs = [
    { type: "donut", title: "运行状态分布", items: [{ name: "运行", value: 3600.125, unit: "s" }, { name: "停机", value: 600, unit: "s" }] },
    { type: "bar", title: "故障与报警分布", xAxis: ["10:00", "11:00", "12:00"], series: [{ name: "故障", data: [2, 0, 1] }, { name: "报警", data: [1, 3, 0] }] },
    { type: "line", title: "关键参数趋势", xAxis: ["10:00", "11:00", "12:00"], yAxes: [{ name: "V", min: 0, max: 900 }, { name: "°C", min: 0, max: 100 }],
      series: [{ name: "母线电压", data: [562.43, 720, 563.1], unit: "V" }, { name: "温度", data: [42, 48, 43], unit: "°C", yAxisIndex: 1 }],
      markLines: [{ yAxis: 800, label: "参考限值" }] },
  ];
  const report = "# 3# 变频电机 · 运行报告\n\n" + specs.map((spec) => "```chart\n" + JSON.stringify(spec) + "\n```").join("\n\n") + "\n\n[A5E03379753 · P2]";
  const audit = await fixtures(page, false, { ...session, messages: [
    message({ id: 1, role: "user", content: "生成运行报告" }), message({ id: 2, content: report }),
  ] });
  await page.route("**/api/v1/diagnoses/record-1", (route) => route.fulfill({ json: { ...diagnosis, markdown_report: report } }));
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/workspace?session=session-1");
  await expect(page.locator(".report-chart canvas")).toHaveCount(3);
  const line = page.getByRole("img", { name: "关键参数趋势" });
  await line.scrollIntoViewIfNeeded();
  const before = await line.screenshot();
  await line.hover({ position: { x: 180, y: 120 } });
  await expect.poll(async () => (await line.screenshot()).equals(before)).toBe(false);
  // Canvas legend toggles an actual plotted series (not a synthetic DOM control).
  await page.mouse.move(0, 0);
  const bounds = (await line.boundingBox())!;
  const legend = () => page.screenshot({ clip: { x: bounds.x + bounds.width / 2 - 90, y: bounds.y + 292, width: 180, height: 28 } });
  const unselected = await legend();
  await line.click({ position: { x: bounds.width / 2 - 40, y: 308 } });
  await page.mouse.move(0, 0);
  await expect.poll(async () => (await legend()).equals(unselected)).toBe(false);
  await line.click({ position: { x: bounds.width / 2 - 40, y: 308 } });
  await page.mouse.move(0, 0);
  await expect.poll(async () => (await legend()).equals(unselected)).toBe(true);
  await page.getByRole("button", { name: "复制回答", exact: true }).click();
  await expect(page.getByRole("button", { name: "已复制", exact: true })).toBeVisible();
  // Windows clipboard normalizes LF to CRLF; the Markdown content is unchanged.
  expect((await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, "\n")).toBe(report);
  const downloaded = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 Markdown", exact: true }).click();
  expect((await downloaded).suggestedFilename()).toMatch(/^TuAgent-\d{4}-\d{2}-\d{2}-3# 变频电机 · 运行报告\.md$/);
  await page.setViewportSize({ width: 390, height: 844 });
  await line.scrollIntoViewIfNeeded();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: ".smoke/stage-d-charts-mobile.png" });
  await page.getByRole("button", { name: "[A5E03379753 · P2]" }).click();
  await expect(page.getByRole("dialog", { name: "手册原文溯源" })).toBeVisible();
  await expect(page.getByLabel("PDF 页码")).toHaveValue("2");
  await page.goto("/reports");
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.locator(".report-main").first().click();
  await page.getByRole("button", { name: "Markdown", exact: true }).click();
  await expect(page.getByRole("dialog").locator(".report-chart canvas")).toHaveCount(3);
  await page.getByRole("img", { name: "运行状态分布" }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: ".smoke/stage-d-report-desktop.png" });
  expect(audit.errors).toEqual([]);
});

test("Stage 4 command palette supports shortcuts, keyboard navigation and native dialog dismissal", async ({ page }) => {
  const audit = await fixtures(page, true);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/reports");
  await expect(page.getByRole("heading", { name: "诊断报告库" })).toBeVisible();
  expect(audit.requests.filter((request) => request.path === "/sessions")).toHaveLength(0);
  const trigger = page.getByRole("button", { name: "快捷命令", exact: true });
  await trigger.focus();
  await page.keyboard.press("Control+k");
  const palette = page.getByRole("dialog", { name: "快捷命令" });
  const input = palette.getByRole("combobox");
  await expect(input).toBeFocused();
  await expect(palette.getByRole("option", { name: /管理后台/ })).toBeVisible();
  await expect(palette.getByRole("option", { name: /G120 母线过压故障排查/ })).toBeVisible();
  const box = (await palette.boundingBox())!;
  expect(Math.abs(box.x + box.width / 2 - 640)).toBeLessThan(2);
  expect(Math.abs(box.y + box.height / 2 - 400)).toBeLessThan(2);
  await page.screenshot({ path: ".smoke/stage4-command-desktop.png" });
  await page.keyboard.press("Escape");
  await expect(palette).not.toBeVisible();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await input.fill("PDF");
  await input.press("ArrowDown");
  await input.press("Enter");
  await expect(page).toHaveURL(/\/manuals$/);
  await expect(palette).not.toBeVisible();
  await expect(page.getByText("含向量索引", { exact: true })).toBeVisible();
  await expect(page.getByText(/查询可回退到规则检索/)).toBeVisible();
  await page.keyboard.press("Meta+k");
  await input.fill("过压");
  await expect(palette.getByRole("option", { name: /G120 母线过压故障排查/ })).toBeVisible();
  await input.press("Enter");
  await expect(page).toHaveURL(/\/workspace\?session=session-1$/);
  await expect(palette).not.toBeVisible();
  await page.getByRole("link", { name: "诊断报告库" }).click();
  await trigger.click();
  await input.fill("新建");
  await input.press("Enter");
  await expect(page).toHaveURL(/\/workspace$/);
  await expect(palette).not.toBeVisible();
  expect(audit.requests.filter((request) => request.path === "/sessions" && request.method === "POST")).toHaveLength(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await trigger.click();
  await expect(input).toBeFocused();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  const mobile = (await palette.boundingBox())!;
  expect(mobile.x).toBeGreaterThanOrEqual(15);
  expect(mobile.x + mobile.width).toBeLessThanOrEqual(375);
  await page.screenshot({ path: ".smoke/stage4-command-mobile.png" });
  await page.mouse.click(4, 4);
  await expect(palette).not.toBeVisible();
  expect(audit.errors).toEqual([]);
});

const session: SessionDetail = {
  id: "session-1",
  title: "G120 母线过压故障排查",
  default_source: "sim_f30002_overvoltage",
  default_window_mode: "last_seconds",
  default_last_seconds: 3600,
  default_start_ms: null,
  default_end_ms: null,
  manual_scope: "all",
  model_name: null,
  message_count: 3,
  total_tokens: 1540,
  last_message_at: "2026-12-01T01:00:00Z",
  created_at: "2026-12-01T00:00:00Z",
  updated_at: "2026-12-01T01:00:00Z",
  diagnosis_records: [diagnosis],
  messages: [
    message({
      id: 1,
      role: "user",
      content: "分析最近 1 小时跳闸原因，并核对手册依据。",
    }),
    message({
      id: 2,
      tool_calls_json: [
        {
          id: "call-1",
          name: "find_code_events",
          arguments: '{"table_name":"sim_f30002_overvoltage"}',
        },
      ],
    }),
    message({
      id: 3,
      role: "tool_result",
      tool_call_id: "call-1",
      content: "确认 F30002 新触发一次。",
    }),
    message({
      id: 4,
      content:
        "### 诊断结论\n检测到 **F30002** 过压事件。母线电压最高达到 **850 V**，已归档遥测证据及手册引用。\n\n| 信号 | 观测值 |\n| --- | --- |\n| 母线电压 | 850 V |\n| 电机温度 | 42 °C |\n\n建议核实制动电阻与减速时间配置。[A5E03379753 · P1]",
    }),
  ],
};
const manual: Manual = {
  id: "manual-1",
  owner_id: tokens.user.id,
  scope: "private",
  file_name: "SINAMICS_G120_List_Manual.pdf",
  file_size_bytes: 210000,
  sha256: "test-sha",
  document_number: "A5E03379753",
  edition: "04/2018",
  device_series: "G120_SIM",
  language: "en",
  control_units: ["CU240E-2"],
  firmware_versions: ["V4.7 SP10"],
  page_start: null,
  page_end: null,
  status: "ready",
  indexed_entries_count: 812,
  has_vectors: true,
  error_message: null,
  created_at: "2026-12-01T00:00:00Z",
  latest_job: null,
};
function resolvedManual(item: Manual): ResolvedManual {
  return { ...item, source: "manual", matched_by: "metadata", canonical_document_number: item.document_number,
    canonical_edition: item.edition, file_path: `/manuals/${item.id}/file` };
}
function pdfFixture(pageCount = 2) {
  const stream = "BT /F1 22 Tf 32 722 Td (SINAMICS G120) Tj 0 -30 Td /F1 14 Tf (Evidence fixture) Tj ET\n"
    + "% range test padding\n".repeat(11000);
  const citationStream = `BT /F1 22 Tf 32 722 Td (SINAMICS G120) Tj 0 -32 Td /F1 14 Tf (A5E33839529   |   02/2023) Tj 0 -24 Td (Citation preview fixture   /   Page 905) Tj ET\n`;
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    `<< /Type /Pages /Kids [${Array.from({ length: pageCount }, (_, i) => `${i + 6} 0 R`).join(" ")}] /Count ${pageCount} >>`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}endstream`,
    `<< /Length ${Buffer.byteLength(citationStream)} >>\nstream\n${citationStream}endstream`,
    ...Array.from({ length: pageCount }, (_, i) =>
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${i + 1 === 905 ? 5 : 4} 0 R >>`),
  ];
  let text = "%PDF-1.4\n";
  const offsets = [0];
  let length = Buffer.byteLength(text);
  objects.forEach((value, i) => {
    offsets.push(length);
    const object = `${i + 1} 0 obj\n${value}\nendobj\n`;
    text += object;
    length += Buffer.byteLength(object);
  });
  const xref = length;
  text += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets
    .slice(1)
    .map((n) => `${String(n).padStart(10, "0")} 00000 n \n`)
    .join("")}trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(text);
}
const samplePdf = pdfFixture();
const baselinePdf = pdfFixture(942);

async function fixtures(page: Page, admin = false, initial: SessionDetail = session, role: "admin" | "engineer" | "guest" = admin ? "admin" : "engineer", devices?: string[]) {
  const errors: string[] = [],
    requests: { path: string; method: string; body: unknown }[] = [],
    ranges: string[] = [];
  const user = { ...tokens.user, role, ...accessFor(role, devices) };
  let assigned: string[] = [];
  let colleagueQuota = quotaFixture({ ...defaultOverrides, daily_token_limit: 400000 });
  let current = structuredClone(initial),
    polls = 0,
    uploaded = false;
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(
    (value) =>
      sessionStorage.setItem(
        "tuagent-auth",
        JSON.stringify({ state: value, version: 0 }),
      ),
    {
      accessToken: tokens.access_token,
      refreshToken: tokens.refresh_token,
      user,
    },
  );
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request(),
      url = new URL(req.url()),
      path = url.pathname.replace("/api/v1", ""),
      method = req.method();
    if (path === "/health") {
      await route.continue();
      return;
    }
    requests.push({ path, method, body: req.postData() });
    expect(req.headers().authorization).toBe("Bearer old-access");
    const send = (data: unknown, status = 200) =>
      route.fulfill({
        status,
        contentType: "application/json",
        body: JSON.stringify(data),
      });
    const paged = (items: unknown[]) => ({
      items,
      page: 1,
      page_size: 20,
      total: items.length,
    });
    if (path === "/users/me/quota") return send(quotaFixture());
    if (path === "/users/me")
      return send({
        ...user,
        stats: {
          session_count: 1,
          diagnosis_record_count: 1,
          private_manual_count: 1,
        },
      });
    if (path === "/sessions" && method === "GET") return send(paged([current]));
    if (path === "/sessions" && method === "POST") {
      current = { ...current, messages: [], diagnosis_records: [] };
      return send(current, 201);
    }
    if (path === "/sessions/session-1" && method === "PATCH") {
      current = { ...current, ...req.postDataJSON() };
      return send(current);
    }
    if (path === "/sessions/session-1") return send(current);
    if (
      path === "/sessions/session-1/runs" ||
      path === "/sessions/session-1/continue"
    ) {
      const prompt =
        method === "POST" && req.postData() ? req.postDataJSON().prompt : null;
      if (prompt)
        current.messages.push(
          message({ id: 30, role: "user", content: prompt }),
        );
      current.messages.push(
        message({
          id: 31,
          role: "assistant",
          content: "流式诊断已完成，母线电压需现场复核。",
        }),
      );
      const sequence = [
        ["run_start", { run_id: "run-1", session_id: current.id }],
        ["turn_start", { turn: 1 }],
        [
          "assistant_tool_calls",
          {
            turn: 1,
            tool_calls: [
              {
                id: "live-call",
                name: "summarize_device_health",
                arguments: "{}",
              },
            ],
          },
        ],
        [
          "tool_start",
          {
            turn: 1,
            tool_call_id: "live-call",
            tool_name: "summarize_device_health",
          },
        ],
        [
          "tool_end",
          {
            turn: 1,
            tool_call_id: "live-call",
            duration_ms: 42,
            is_error: false,
            summary: "健康汇总完成",
          },
        ],
        [
          "text_delta",
          { turn: 2, delta: "流式诊断已完成，母线电压需现场复核。" },
        ],
        [
          "diagnosis_record",
          { record_id: diagnosis.id, record: diagnosis.record_json },
        ],
        ["run_end", { status: "completed", can_continue: true }],
      ];
      return route.fulfill({
        contentType: "text/event-stream",
        body: sequence
          .map(
            ([event, data]) =>
              `event: ${event}\ndata: ${JSON.stringify({ run_id: "run-1", ...(data as object) })}\n\n`,
          )
          .join(""),
      });
    }
    if (path === "/telemetry/sources")
      return send({
        items: [
          {
            table_name: "sim_f30002_overvoltage",
            description: "3# 变频电机",
            display_name: "3# 变频电机", device_id: "DEV-03", model_series: "SINAMICS G120",
            profile_version: "g120_sim_v1",
          },
        ],
      });
    if (path.endsWith("/metadata"))
      return send({
        fields: [
          "dc_voltage",
          "speed_actual",
          "current_actual",
          "motor_temp",
          "actual_power",
          "torque_actual",
          "inverter_temp",
        ].map((field_name, i) => ({
          field_name,
          description: [
            "母线电压",
            "实际转速",
            "实际电流",
            "电机温度",
            "实际功率",
            "实际转矩",
            "逆变器温度",
          ][i],
          canonical_unit: ["V", "rpm", "A", "°C", "kW", "Nm", "°C"][i],
        })),
      });
    if (path.endsWith("/series")) {
      const fields = url.searchParams.get("fields")!.split(",");
      return send({
        table_name: current.default_source,
        fields: fields.map((name, i) => ({
          name,
          unit: ["V", "rpm", "A", "°C"][i],
        })),
        points: Array.from({ length: 60 }, (_, i) => ({
          id: i,
          timestamp_ms: 1796083200000 + i * 60000,
          ...Object.fromEntries(
            fields.map((name, j) => [
              name,
              (j + 1) * 40 + Math.sin(i / 4) * 10,
            ]),
          ),
        })),
        fault_markers: [
          {
            code: "F30002",
            code_field: "fault_code",
            timestamp_ms: 1796085000000,
          },
        ],
        downsampled: true,
        markers_truncated: false,
      });
    }
    if (path.endsWith("/health"))
      return send({
        status: "ok",
        status_breakdown: {
          RUNNING: { duration_ratio: 0.8 },
          STOPPED: { duration_ratio: 0.1 },
          FAULT: { duration_ratio: 0.1 },
        },
        fault_summary: { new_trigger_count: 1 },
        alarm_summary: { new_trigger_count: 0 },
      });
    if (path === "/diagnoses") return send(paged([diagnosis]));
    if (path.endsWith("/export"))
      return route.fulfill({
        contentType: "text/markdown",
        headers: {
          "Content-Disposition": 'attachment; filename="record-1.md"',
        },
        body: "# Diagnosis",
      });
    if (path === "/diagnoses/record-1") return send(diagnosis);
    if (path === "/manuals/inspect") return send({ sha256: "test-sha", page_count: 2,
      matches_baseline: false, duplicate_scopes: [], detected: { document_number: manual.document_number,
        edition: manual.edition, language: manual.language, device_series: manual.device_series,
        control_units: manual.control_units, firmware_versions: manual.firmware_versions } });
    if (path === "/manuals/resolve") return send({ items: url.searchParams.get("document_number") === manual.document_number
      ? [resolvedManual(manual)] : [] });
    if (path === "/manuals/upload") {
      uploaded = true;
      return send(
        { manual_id: manual.id, job_id: "job-1", manual, job: {} },
        202,
      );
    }
    if (path === "/manuals") {
      polls++;
      const q = url.searchParams.get("q");
      return send(
        paged(
          q === "BASELINE"
            ? []
            : [
                {
                  ...manual,
                  ...(uploaded && polls < 4
                    ? {
                        status: "indexing",
                        latest_job: { progress_pct: 60, status: "indexing" },
                      }
                    : {}),
                },
              ],
        ),
      );
    }
    if (path.endsWith("/file")) {
      const bytes = path.startsWith("/manuals/baseline/") ? baselinePdf : samplePdf,
        range = req.headers().range;
      if (range) {
        ranges.push(range);
        const [start, end] = range.replace("bytes=", "").split("-").map(Number),
          last = Math.min(end, bytes.length - 1);
        return route.fulfill({
          status: 206,
          contentType: "application/pdf",
          headers: {
            "Accept-Ranges": "bytes",
            "Content-Range": `bytes ${start}-${last}/${bytes.length}`,
            "Content-Length": String(last - start + 1),
          },
          body: bytes.subarray(start, last + 1),
        });
      }
      return route.fulfill({
        contentType: "application/pdf",
        headers: {
          "Accept-Ranges": "bytes",
          "Content-Length": String(bytes.length),
        },
        body: bytes,
      });
    }
    if (path.endsWith("/jobs"))
      return send({
        items: [
          {
            id: "job-1",
            status: "succeeded",
            progress_pct: 100,
            created_at: "2026-12-01T00:00:00Z",
            log_summary: "解析成功",
          },
        ],
      });
    if (path === "/traces")
      return send({
        ...paged([
          {
            run_id: "run-1",
            session_id: "session-1",
            status: "completed",
            started_at: "2026-12-01T01:00:00Z",
          },
        ]),
        usage: {},
      });
    if (path.endsWith("/trace"))
      return send({
        run_id: "run-1",
        status: "completed",
        duration_ms: 1000,
        input_tokens: 1200,
        output_tokens: 340,
        total_tokens: 1540,
        model_name: "fixture-model",
        spans_json: {
          start: 10,
          turns: [
            {
              turn: 1,
              start: 10,
              duration_ms: 1000,
              status: "completed",
              tools: [
                {
                  name: "find_code_events",
                  start: 10.2,
                  duration_ms: 200,
                  status: "completed",
                },
                {
                  name: "search_manual",
                  start: 10.2,
                  duration_ms: 300,
                  status: "completed",
                },
              ],
            },
          ],
        },
      });
    if (path === "/admin/overview")
      return send({
        user_count: 8,
        session_count: 32,
        diagnosis_count: 12,
        manual_count: 4,
        last_7_days: {
          daily: Array.from({ length: 7 }, (_, i) => ({
            date: `2026-11-${24 + i}`,
            run_count: i + 1,
            total_tokens: 1000 * i,
            avg_duration_ms: i ? 4000 : null,
          })),
        },
      });
    if (path === "/admin/usage/summary") {
      const day = url.searchParams.get("day");
      return send({ day, items: day === colleagueQuota.day ? [{
        user_id: "other", username: "colleague", display_name: "其他工程师", model_name: "diagnostic-model",
        runs: 5, failed_runs: 1, error_rate: 0.2, input_tokens: 400000, output_tokens: 35000,
        total_tokens: 435000, estimated_cost_usd: "0.125",
      }] : [] });
    }
    if (path === "/admin/users")
      return send({
        quota_defaults: quotaDefaults,
        ...paged([
          { ...user, quota: quotaFixture() },
          {
            ...user,
            id: "other",
            username: "colleague",
            display_name: "其他工程师",
            assigned_devices: assigned,
            quota: colleagueQuota,
            role: "engineer",
          },
        ]),
      });
    if (path === "/admin/users/other/quota" && method === "PATCH") {
      colleagueQuota = quotaFixture({ ...colleagueQuota.overrides, ...req.postDataJSON() });
      return send(colleagueQuota);
    }
    if (path === "/admin/users/other/devices" && method === "PUT") {
      assigned = req.postDataJSON().table_names;
      return send({ user_id: "other", assigned_devices: assigned });
    }
    if (path.startsWith("/admin/users/"))
      return send({ ...user, id: "other", ...req.postDataJSON() });
    return route.fulfill({ status: 204 });
  });
  return { errors, requests, ranges, pollCount: () => polls, setSession: (value: SessionDetail) => { current = value; } };
}
for (const width of [1280, 390]) {
  test(`quota management, daily usage and account quota at ${width}px`, async ({ page }) => {
    const audit = await fixtures(page, true);
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await page.goto("/admin");
    const day = page.getByLabel("UTC 日期");
    const usage = page.getByRole("table", { name: "按日用量与费用明细" });
    await expect(usage).toContainText("diagnostic-model");
    const today = await day.inputValue();
    const row = page.getByRole("row").filter({ has: page.getByRole("button", { name: "为 colleague 配置配额" }) });
    await expect(row).toContainText("已用尽");
    const edit = row.getByRole("button", { name: "为 colleague 配置配额" });
    const dialog = page.getByRole("dialog");
    async function capture(view: string) {
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
      await page.screenshot({ animations: "disabled", path: `../docs/evidence/v5.3-quota-management/quota-${view}-${width}.png` });
    }
    await edit.scrollIntoViewIfNeeded();
    await capture("admin");
    await edit.click();
    await dialog.getByRole("button", { name: "200 万" }).click();
    await dialog.getByLabel(/最大并发运行数/).fill("4");
    await capture("modal");
    await dialog.getByRole("button", { name: "保存配额" }).click();
    await expect(row).toContainText("435,000 / 2,000,000");
    await expect(row).toContainText("并发 4");
    await edit.click();
    await dialog.getByRole("radio", { name: "不限额" }).check();
    await dialog.getByRole("button", { name: "保存配额" }).click();
    await expect(row).toContainText("435,000 / 不限");
    await edit.click();
    await dialog.getByRole("button", { name: "恢复系统默认" }).click();
    await expect(row).toContainText("435,000 / 500,000");
    await expect(row).not.toContainText("自定义");
    await day.fill("2020-01-01");
    await expect(page.getByText("所选 UTC 日期暂无运行记录")).toBeVisible();
    await day.fill(today);
    await expect(usage).toContainText("20%");
    await page.getByRole("button", { name: "账户信息" }).click();
    const account = page.locator(".account-popover");
    await expect(account).toContainText("剩余 65,000 Token");
    await capture("account");
    expect(audit.errors).toEqual([]);
  });
}

test("workspace shows quota recovery guidance and the failed request ID", async ({ page }) => {
  await fixtures(page);
  await page.route("**/api/v1/sessions/session-1/runs", (route) => route.fulfill({
    status: 429, headers: { "X-Request-Id": "quota-e2e" },
    json: { error: { code: "QUOTA_EXCEEDED", message: "今日诊断配额已用尽" } },
  }));
  await page.goto("/workspace?session=session-1");
  await page.getByRole("textbox", { name: "诊断问题" }).fill("检查设备");
  await page.getByRole("button", { name: "开始诊断" }).click();
  const alert = page.getByRole("alert").filter({ hasText: "QUOTA_EXCEEDED" });
  await expect(alert).toContainText("UTC 次日 00:00");
  await expect(alert).toContainText("管理后台调高配额");
  await expect(alert).toContainText("quota-e2e");
});

test("real FastAPI health is reachable through the built frontend proxy", async ({
  request,
}) => {
  const response = await request.get("/api/v1/health");
  expect(response.status()).toBe(200);
  expect(await response.json()).toEqual({
    status: "ok",
    checks: { app_database: "ok" },
  });
  const html = await request.get("/login");
  expect(await html.text()).toContain("/assets/");
});
test("register, logout and email login use the authentication contract", async ({
  page,
}) => {
  const calls: { path: string; body: Record<string, string> }[] = [];
  await page.route("**/api/v1/**", async (route) => {
    const path = new URL(route.request().url()).pathname.replace("/api/v1", "");
    if (path.startsWith("/auth/"))
      calls.push({ path, body: route.request().postDataJSON() });
    if (path === "/auth/logout") return route.fulfill({ status: 204 });
    const data =
      path === "/auth/login"
        ? tokens
        : path === "/auth/register"
          ? tokens.user
          : path === "/users/me"
            ? {
                ...tokens.user,
                stats: {
                  session_count: 0,
                  diagnosis_record_count: 0,
                  private_manual_count: 0,
                },
              }
            : { items: [], total: 0, page: 1, page_size: 20 };
    return route.fulfill({
      status: path === "/auth/register" ? 201 : 200,
      contentType: "application/json",
      body: JSON.stringify(data),
    });
  });
  await page.goto("/login");
  await page.getByRole("button", { name: "注册游客账号" }).click();
  await page.getByLabel("用户名", { exact: true }).fill("engineer");
  await page.getByLabel("邮箱", { exact: true }).fill("engineer@example.test");
  await page.getByLabel("密码", { exact: true }).fill("fixture-password");
  await page.getByLabel("确认密码", { exact: true }).fill("fixture-password");
  await page.getByRole("button", { name: "注册并进入工作台" }).click();
  await expect(
    page.getByRole("textbox", { name: "诊断问题" }),
  ).toBeFocused();
  expect(calls[0]).toMatchObject({
    path: "/auth/register",
    body: {
      username: "engineer",
      email: "engineer@example.test",
      display_name: "engineer",
    },
  });
  await page.getByRole("button", { name: "退出登录" }).click();
  await expect(page.getByRole("button", { name: "登录工作台" })).toBeVisible();
  expect(calls.find((call) => call.path === "/auth/logout")?.body).toEqual({
    refresh_token: tokens.refresh_token,
  });
  await page.getByLabel("用户名或邮箱").fill("engineer@example.test");
  await page.getByLabel("密码", { exact: true }).fill("fixture-password");
  await page.getByRole("button", { name: "登录工作台" }).click();
  await expect(
    page.getByRole("textbox", { name: "诊断问题" }),
  ).toBeFocused();
  expect(calls.at(-1)).toMatchObject({
    path: "/auth/login",
    body: { username: "engineer@example.test" },
  });
});
test("Stage C workspace device selection, final-only history, on-demand PDF Range and SSE", async ({ page }) => {
  const state = await fixtures(page);
  await page.goto("/workspace?session=session-1");
  await expect(page.getByRole("heading", { name: "诊断结论" })).toBeVisible();
  await expect(page.getByRole("complementary", { name: "分析规划" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "管理后台" })).toHaveCount(0);
  await expect(page.locator(".context-pill-bar button")).toHaveCount(1);
  await page.getByRole("button", { name: "目标设备" }).click();
  await expect(page.getByRole("button", { name: /3# 变频电机 DEV-03/ })).toBeVisible();
  await expect(page.locator("body")).not.toContainText("sim_f30002_overvoltage");
  await page.getByRole("button", { name: "由问题自动识别" }).click();
  await expect.poll(() => state.requests.some((r) => r.method === "PATCH" && String(r.body).includes('"default_source":null'))).toBe(true);
  await expect(page.getByRole("button", { name: "时间窗口" })).toHaveCount(0);
  await expect(page.getByRole("tab")).toHaveCount(0);
  await expect(page.locator(".chat-messages .tool-timeline")).toHaveCount(0);
  expect(state.requests.some((r) => /\/(metadata|series|health|trace)$/.test(r.path) || r.path === "/traces" || r.path === "/diagnoses/record-1")).toBe(false);
  expect(state.requests.some((r) => r.path === "/manuals")).toBe(false);
  await page.getByRole("button", { name: "[A5E03379753 · P1]" }).click();
  const modal = page.getByRole("dialog", { name: "手册原文溯源" });
  await expect(modal).toBeVisible();
  await expect(modal.locator('canvas[aria-label^="PDF 第"]')).toHaveAttribute("width", /[1-9]\d+/);
  await expect.poll(() => state.ranges.length).toBeGreaterThan(0);
  await page.getByRole("button", { name: "关闭弹窗" }).click();
  await expect(modal).toHaveCount(0);
  await page.getByRole("textbox", { name: "诊断问题" }).fill("检查 3# 变频电机最近 1 小时运行状态");
  await page.getByRole("button", { name: "开始诊断" }).click();
  await expect(page.getByText("流式诊断已完成，母线电压需现场复核。")).toBeVisible();
  await expect(page.getByRole("complementary", { name: "分析规划" })).toHaveCount(0);
  expect(state.errors).toEqual([]);
});

const healthSnapshot = {
  table_name: "sim_normal",
  requested_range: { start_beijing: "2026-12-01 08:00:00", end_beijing: "2026-12-01 09:00:00" },
  status_breakdown: { RUNNING: { duration_ratio: 0.8 }, STOPPED: { duration_ratio: 0.1 }, FAULT: { duration_ratio: 0.1 } },
  fault_summary: { new_trigger_count: 1 }, alarm_summary: { new_trigger_count: 0 },
  signal_stats: { dc_voltage: { latest: 540, min: 510, max: 850, unit: "V" },
    speed_actual: { latest: 1450, min: 0, max: 1500, unit: "rpm" },
    current_actual: { latest: 12.5, min: 0, max: 18, unit: "A" }, motor_temp: { latest: 42, min: 30, max: 43, unit: "°C" } },
};
const healthCall = { id: "health", name: "summarize_device_health",
  arguments: '{"table_name":"sim_normal","start_ms":1796083200000,"end_ms":1796086800000}' };
const liveSession: SessionDetail = { ...session, default_source: null, default_window_mode: "none", diagnosis_records: [],
  title: "设备运行健康检查", messages: [
    message({ id: 1, role: "user", content: "分析 sim_normal 的设备健康与故障线索。" }),
    message({ id: 2, tool_calls_json: [healthCall, { id: "events", name: "find_code_events", arguments: '{"table_name":"sim_normal","code_field":"fault_code"}' },
      { id: "manual", name: "lookup_drive_code", arguments: '{"code":"F30002"}' }] }),
    message({ id: 3, role: "tool_result", tool_call_id: "health", details_json: healthSnapshot }),
    message({ id: 4, role: "tool_result", tool_call_id: "events", details_json: { code_field: "fault_code", new_trigger_count: 1, event_count: 2,
      latest_trigger: { code: "F30002", time_beijing: "2026-12-01 08:50:00" } } }),
    message({ id: 5, role: "tool_result", tool_call_id: "manual", details_json: { hits: [
      { code: "F30002", document_number: "A5E03379753", edition: "04/2018", pdf_page: 1, excerpt: "The DC link voltage is too high." },
    ] } }),
    message({ id: 6, content: "### 运行健康摘要\n运行时间占比 **80%**，确认一次 **F30002** 新触发。建议结合手册原文复核。[A5E03379753 · P1]\n\n| fault_code | alarm_code | dc_voltage |\n| --- | --- | --- |\n| F30002 | — | 850 V |\n\n采样依据：`sim_normal/g120_sim_v1/point/1234567890`。" }),
  ],
};

test("Stage C history planning, tool fallback and responsive layout", async ({ page }) => {
  const state = await fixtures(page, false, liveSession);
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: width === 1280 ? 800 : 844 });
    await page.goto("/workspace?session=session-1");
    await expect(page.getByRole("heading", { name: "运行健康摘要" })).toBeVisible();
    await expect(page.getByRole("complementary", { name: "分析规划" })).toHaveCount(0);
    await expect(page.locator(".chat-messages .message.assistant")).toHaveCount(1);
    await expect(page.locator(".chat-messages")).not.toContainText("sim_normal");
    await page.getByRole("button", { name: /步分析 · 查看过程/ }).click();
    const panel = page.getByRole("complementary", { name: "分析规划" });
    await expect(panel).toBeVisible();
    await expect(panel.getByRole("list", { name: "规划步骤" })).toContainText("设备运行健康统计");
    await expect(panel.locator("details")).not.toHaveAttribute("open");
    await panel.locator("summary").click();
    await expect(panel.locator("details")).toHaveAttribute("open");
    await expect(page.getByRole("tab")).toHaveCount(0);
    expect((await page.locator(".chat-header").boundingBox())!.height).toBe(48);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (width === 1280) {
      const handle = page.getByRole("separator", { name: "调整分析面板宽度" });
      const box = (await handle.boundingBox())!;
      await page.mouse.move(box.x, box.y + 120);
      await page.mouse.down();
      await page.mouse.move(box.x - 60, box.y + 120);
      await page.mouse.up();
      await expect.poll(() => page.evaluate(() => Number(localStorage.getItem("tuagent-inspector-width")))).toBe(480);
      await handle.dblclick();
      await expect.poll(() => page.evaluate(() => Number(localStorage.getItem("tuagent-inspector-width")))).toBe(420);
    }
    await page.screenshot({ path: `.smoke/stage-c-plan-${width}.png`, fullPage: true });
    await panel.getByRole("button", { name: "关闭分析规划" }).click();
    await expect(panel).toHaveCount(0);
    await page.getByRole("button", { name: "[A5E03379753 · P1]" }).click();
    await expect(page.getByRole("dialog", { name: "手册原文溯源" })).toBeVisible();
    await expect(page.locator('canvas[aria-label^="PDF 第"]')).toHaveAttribute("width", /[1-9]\d+/);
    await page.getByRole("button", { name: "关闭弹窗" }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  expect(state.requests.some((r) => /\/(series|metadata|health|trace)$/.test(r.path) || r.path === "/traces")).toBe(false);
  expect(state.errors).toEqual([]);
});

test("Stage C streaming moves narration, updates plans, auto-closes and restores persisted planning", async ({ page }) => {
  const plan = { status: "ok", goal: "检查 3# 变频电机", steps: [{ id: "h", title: "汇总运行状态", status: "in_progress", detail: "正在统计所选时段" }] };
  const done = { ...plan, steps: [{ ...plan.steps[0], status: "done", detail: "统计已完成" }] };
  const finalSession = { ...liveSession, messages: [
    message({ id: 1, role: "user", content: plan.goal }),
    message({ id: 2, content: "我先查询", tool_calls_json: [{ id: "p", name: "update_plan", arguments: "{}" }] }),
    message({ id: 3, role: "tool_result", tool_call_id: "p", details_json: done }),
    message({ id: 4, content: "最终回答：设备运行平稳。" }),
  ] };
  const state = await fixtures(page, false, { ...liveSession, messages: [] });
  await page.addInitScript(() => {
    const fetchOriginal = window.fetch;
    window.fetch = async (input, init) => {
      if (String(input).endsWith("/sessions/session-1/runs")) {
        return new Response(new ReadableStream<Uint8Array>({ start(controller) {
          (window as unknown as { emit: (event: string, data: object, close: boolean) => void }).emit = (event, data, close) => {
            controller.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify({ run_id: "run-1", ...data })}\n\n`));
            if (close) controller.close();
          };
        } }), { headers: { "Content-Type": "text/event-stream" } });
      }
      return fetchOriginal(input, init);
    };
  });
  const emit = (event: string, data: object, close = false) => page.evaluate(({ event, data, close }) =>
    (window as unknown as { emit: (event: string, data: object, close: boolean) => void }).emit(event, data, close), { event, data, close });
  await page.goto("/workspace?session=session-1");
  await page.getByRole("textbox", { name: "诊断问题" }).fill(plan.goal);
  await page.getByRole("button", { name: "开始诊断" }).click();
  const panel = page.getByRole("complementary", { name: "分析规划" });
  await expect(panel).toHaveCount(0);
  await emit("run_start", { session_id: "session-1" });
  await emit("text_delta", { turn: 1, delta: "我先查询" });
  await expect(page.locator(".chat-messages")).not.toContainText("我先查询");
  await emit("assistant_tool_calls", { turn: 1, tool_calls: [{ id: "p", name: "update_plan", arguments: "{}" }] });
  await expect(panel).toBeVisible();
  await expect(page.locator(".chat-messages")).not.toContainText("我先查询");
  await emit("plan_update", { turn: 1, ...plan });
  await expect(panel).toContainText("正在统计所选时段");
  await page.getByRole("button", { name: "折叠分析规划" }).click();
  await emit("plan_update", { turn: 1, ...done });
  await expect(panel).toHaveCount(0);
  await page.getByRole("button", { name: "展开分析规划" }).click();
  await expect(panel).toContainText("统计已完成");
  await emit("text_delta", { turn: 2, delta: "最终回答：设备运行平稳。" });
  state.setSession(finalSession);
  await emit("run_end", { status: "completed", can_continue: false, duration_ms: 1500 }, true);
  await expect(page.getByRole("button", { name: "开始诊断" })).toBeVisible();
  await page.clock.install();
  await page.clock.fastForward(1500);
  await expect(panel).toBeVisible(); // manual open pins this run
  await page.reload();
  await expect(panel).toHaveCount(0);
  await page.getByRole("button", { name: /步分析 · 查看过程/ }).click();
  await expect(panel).toContainText("统计已完成");
  await expect(page.locator(".chat-messages")).not.toContainText("我先查询");
  // A fresh run resets the prior manual preference and closes after exactly one second.
  await page.getByRole("textbox", { name: "诊断问题" }).fill("再检查一次");
  await page.getByRole("button", { name: "开始诊断" }).click();
  await emit("run_start", { session_id: "session-1" });
  await emit("plan_update", { turn: 1, ...done });
  await page.clock.pauseAt(await page.evaluate(() => Date.now() + 100));
  await emit("run_end", { status: "completed", can_continue: false, duration_ms: 1500 }, true);
  await expect(page.getByRole("button", { name: "开始诊断" })).toBeVisible();
  await page.clock.fastForward(999);
  await expect(panel).toBeVisible();
  await page.clock.fastForward(1);
  await expect(panel).toHaveCount(0);
  expect(state.errors).toEqual([]);
});
test("manual upload, polling, task history and PDF preview", async ({
  page,
}) => {
  const state = await fixtures(page);
  await page.goto("/manuals");
  await page.getByRole("button", { name: "上传 PDF 手册" }).click();
  await page.getByLabel("选择 PDF 文件").setInputFiles({
    name: "fixture.pdf",
    mimeType: "application/pdf",
    buffer: pdfFixture(),
  });
  await page.getByLabel("文档编号", { exact: true }).fill("A5E03379753");
  await page.getByLabel("版次", { exact: true }).fill("04/2018");
  await page.getByLabel("设备系列", { exact: true }).fill("G120_SIM");
  await page.getByLabel("控制单元", { exact: true }).fill("CU240E-2");
  await page.getByLabel("固件版本", { exact: true }).fill("V4.7 SP10");
  await page.getByRole("button", { name: "上传并构建索引" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect
    .poll(state.pollCount, { timeout: 15000 })
    .toBeGreaterThanOrEqual(4);
  await expect(
    page.getByRole("table").getByText("已就绪", { exact: true }),
  ).toBeVisible({
    timeout: 15000,
  });
  expect(state.pollCount()).toBeGreaterThanOrEqual(4);
  await page
    .getByRole("button", { name: "任务历史 SINAMICS_G120_List_Manual.pdf" })
    .click();
  await expect(page.getByText("解析成功")).toBeVisible();
  await page.getByRole("button", { name: "关闭弹窗" }).click();
  await page.screenshot({ path: ".smoke/manuals-desktop.png", fullPage: true });
  expect(state.errors).toEqual([]);
});
test("reports and administrator controls; current admin cannot change self", async ({
  page,
}) => {
  const state = await fixtures(page, true);
  await page.goto("/reports");
  await page
    .getByRole("button", { name: /直流母线过压诊断/ })
    .first()
    .click();
  await expect(
    page.getByRole("link", { name: "打开关联会话" }),
  ).toHaveAttribute("href", "/workspace?session=session-1");
  await page.getByRole("button", { name: "关闭弹窗" }).click();
  await page.getByRole("link", { name: "管理后台" }).click();
  await expect(page.getByRole("heading", { name: "用户管理" })).toBeVisible();
  await expect(
    page.getByRole("switch", { name: "engineer 启用状态" }),
  ).toBeDisabled();
  await page.getByRole("switch", { name: "colleague 启用状态" }).click();
  await expect
    .poll(() =>
      state.requests.some(
        (r) => r.path === "/admin/users/other" && r.method === "PATCH",
      ),
    )
    .toBe(true);
  await page.screenshot({ path: ".smoke/admin-desktop.png", fullPage: true });
  expect(state.errors).toEqual([]);
});
test("mobile login and workspace fit the viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/login");
  await expect(page.getByRole("button", { name: "登录工作台" })).toBeVisible();
  await page.screenshot({ path: ".smoke/login-mobile.png", fullPage: true });
  const state = await fixtures(page);
  await page.goto("/workspace?session=session-1");
  await expect(
    page.getByRole("heading", { name: "诊断结论" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: ".smoke/workspace-mobile.png",
    fullPage: true,
  });
  expect(state.errors).toEqual([]);
});

test("Stage 2 login stays centered and password visibility preserves labels", async ({ page }) => {
  for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
    await page.setViewportSize(viewport);
    await page.goto("/login");
    const password = page.getByLabel("密码", { exact: true });
    await password.fill("fixture-password");
    await page.getByRole("button", { name: "显示密码", exact: true }).click();
    await expect(password).toHaveAttribute("type", "text");
    await page.getByRole("button", { name: "隐藏密码", exact: true }).click();
    await expect(password).toHaveAttribute("type", "password");
    const card = await page.locator(".login-card").boundingBox();
    expect(Math.abs(card!.x + card!.width / 2 - viewport.width / 2)).toBeLessThan(1);
    expect(Math.abs(card!.y + card!.height / 2 - viewport.height / 2)).toBeLessThan(1);
    await password.clear();
    await page.screenshot({ path: `.smoke/stage2-login-${viewport.width}.png`, fullPage: true });
    await page.getByRole("button", { name: "注册游客账号" }).click();
    await expect(page.getByLabel("显示名称", { exact: true })).toBeVisible();
    await expect(page.getByLabel("确认密码", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect((await page.locator(".login-card").boundingBox())!.height).toBeLessThan(viewport.height);
  }
});

test("Stage 2 dialog Select remains interactive in the top layer and submits scope", async ({ page }) => {
  const state = await fixtures(page, true);
  await page.goto("/manuals");
  await page.getByRole("button", { name: "上传 PDF 手册" }).click();
  const dialog = page.getByRole("dialog");
  const modalBox = (await dialog.boundingBox())!;
  const viewport = page.viewportSize()!;
  expect(Math.abs(modalBox.x + modalBox.width / 2 - viewport.width / 2)).toBeLessThan(2);
  expect(Math.abs(modalBox.y + modalBox.height / 2 - viewport.height / 2)).toBeLessThan(2);
  const scope = dialog.getByRole("combobox", { name: "作用域", exact: true });
  await scope.click();
  await expect(dialog.getByRole("listbox")).toBeVisible();
  await dialog.getByRole("option", { name: "全局 · 所有账号可见" }).click();
  await expect(scope).toContainText("全局");
  expect(await dialog.locator("form").evaluate((form) => new FormData(form as HTMLFormElement).get("scope"))).toBe("global");
  await scope.click();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("listbox")).toHaveCount(0);
  await page.getByLabel("选择 PDF 文件").setInputFiles({ name: "fixture.pdf", mimeType: "application/pdf", buffer: pdfFixture() });
  for (const [label, value] of Object.entries({ 文档编号: "A5E03379753", 版次: "04/2018", 设备系列: "G120_SIM", 控制单元: "CU240E-2", 固件版本: "V4.7" })) {
    await dialog.getByLabel(label, { exact: true }).fill(value);
  }
  const uploaded = page.waitForRequest((request) => request.url().endsWith("/manuals/upload"));
  await page.getByRole("button", { name: "上传并构建索引" }).click();
  expect((await uploaded).postData()).toMatch(/name="scope"\r\n\r\nglobal/);
  await expect(dialog).toHaveCount(0);
  expect(state.errors).toEqual([]);
});

test("Stage 2 compact shell, filters and role control fit desktop and mobile", async ({ page }) => {
  const state = await fixtures(page, true);
  for (const width of [1280, 700, 390]) {
    await page.setViewportSize({ width, height: width === 1280 ? 800 : 844 });
    for (const [route, title] of [["manuals", "PDF 知识库"], ["reports", "诊断报告库"], ["admin", "管理后台"]]) {
      await page.goto(`/${route}`);
      await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
      await expect(page.locator(".loading")).toHaveCount(0);
      await expect(page.locator("select")).toHaveCount(0);
      expect((await page.locator(".compact-header").boundingBox())!.height).toBe(56);
      const rail = (await page.locator(".app-sidebar").boundingBox())!;
      expect(width > 700 ? rail.width : rail.height).toBe(width > 700 ? 56 : 52);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      if (width !== 700) await page.screenshot({ path: `.smoke/stage2-${route}-${width}.png`, fullPage: true });
    }
    await page.getByRole("button", { name: "账户信息" }).click();
    await expect(page.locator(".account-popover")).toContainText("我的会话");
    await expect(page.locator(".account-popover")).toBeVisible();
    await expect(page.getByRole("button", { name: "退出登录" })).toBeVisible();
    await page.keyboard.press("Escape");
    await page.goto("/workspace?session=session-1");
    await expect(page.getByRole("heading", { name: "诊断结论" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.goto("/manuals");
  await page.getByRole("combobox", { name: "手册作用域" }).click();
  await page.getByRole("option", { name: "我的私有手册" }).click();
  await expect(page.getByRole("combobox", { name: "手册作用域" })).toContainText("我的私有手册");
  await page.getByRole("combobox", { name: "构建状态" }).click();
  await page.getByRole("option", { name: "已就绪", exact: true }).click();
  await page.goto("/reports");
  await page.getByRole("combobox", { name: "报告设备源" }).click();
  await page.getByRole("option", { name: "3# 变频电机", exact: true }).click();
  await page.getByRole("combobox", { name: "诊断类型" }).click();
  await page.getByRole("option").last().click();
  await page.goto("/admin");
  await expect(page.getByRole("combobox", { name: "engineer 的角色", exact: true })).toBeDisabled();
  await page.getByRole("combobox", { name: "colleague 的角色", exact: true }).click();
  await page.getByRole("option", { name: "管理员", exact: true }).click();
  await expect.poll(() => state.requests.some((r) => r.path === "/admin/users/other" && String(r.body).includes('"role":"admin"'))).toBe(true);
  expect(state.errors).toEqual([]);
});


test("Stage G orders interrupted history, folds retries and completes stale plan steps", async ({ page }) => {
  const call = (id: string, name = "query_telemetry") => ({ id, name, arguments: "{}" });
  const rows = [
    message({ role: "user", content: "旧问题", run_id: "old" }),
    message({ tool_calls_json: [call("old")], run_id: "old" }),
    message({ role: "user", content: "新问题", run_id: "new" }),
    message({ tool_calls_json: [call("a")], run_id: "new" }),
    message({ role: "tool_result", tool_call_id: "a", is_error: true, error_code: "invalid_arguments", run_id: "new" }),
    message({ tool_calls_json: [call("b")], run_id: "new" }),
    message({ role: "tool_result", tool_call_id: "b", run_id: "new" }),
    message({ tool_calls_json: [call("p", "update_plan")], run_id: "new" }),
    message({ role: "tool_result", tool_call_id: "p", run_id: "new" }),
    message({ content: "# 完成新问题", run_id: "new" }),
  ].map((row, index) => ({ ...row, id: index + 1, seq_no: index + 1 })).reverse();
  const audit = await fixtures(page, false, { ...session, messages: rows });
  await page.setViewportSize({ width: 1050, height: 900 });
  await page.goto("/workspace?session=session-1");
  const chat = page.locator(".chat-messages");
  await expect(chat).toContainText("完成新问题");
  const text = await chat.innerText();
  expect(text.indexOf("分析已中断")).toBeLessThan(text.indexOf("新问题"));
  const capsule = page.getByRole("button", { name: "已完成 1 步分析 · 查看过程" });
  const before = await capsule.evaluate((el) => getComputedStyle(el).backgroundColor);
  await capsule.hover();
  await expect.poll(() => capsule.evaluate((el) => getComputedStyle(el).backgroundColor)).not.toBe(before);
  await capsule.click();
  const panel = page.getByRole("complementary", { name: "分析规划" });
  await expect(panel.locator(".plan-step")).toHaveCount(1);
  await expect(panel.locator(".plan-step")).toHaveClass(/done/);
  await expect(panel.locator("summary")).toHaveText("工具记录 · 2 次调用");
  await panel.locator("summary").click();
  await expect(panel).toContainText("参数校验未通过");
  await expect(panel).not.toContainText("invalid_arguments");
  expect(await panel.evaluate((el) => getComputedStyle(el).maxHeight)).toBe("none");
  expect(await panel.locator(".thinking-body").evaluate((el) => getComputedStyle(el).minHeight)).toBe("0px");
  await page.screenshot({ path: ".smoke/stage-g-planning.png", fullPage: true });
  await page.setViewportSize({ width: 1000, height: 900 });
  await expect.poll(() => panel.evaluate((el) => getComputedStyle(el).maxHeight)).toBe("585px");
  const latest = rows.find((row) => row.tool_call_id === "p")!;
  latest.details_json = { status: "ok", goal: "完成核验", steps: [{ id: "end", title: "整理结论", status: "in_progress" }] };
  audit.setSession({ ...session, messages: rows });
  await page.reload();
  await page.getByRole("button", { name: "已完成 1 步分析 · 查看过程" }).click();
  await expect(panel.locator(".plan-step")).toHaveClass(/done/);
  expect(audit.errors).toEqual([]);
});

test("Stage G renders tolerant charts and switches ready manual editions", async ({ page }) => {
  const chart = { type: "line", title: "温度 < 80", subtitle: null, yAxes: [], xAxis: ["10:00", "10:05"],
    series: [{ name: "机组 A", data: [42, 43], unit: "degC", color: "#123456" }, { name: "机组 B", data: [43, 44], unit: null }],
    markLines: [{ yAxis: 80, label: "参考值" }] };
  const zero = { type: "donut", title: "空时段", items: [{ name: "运行", value: 0 }] };
  const answer = `# 运行报告\n\n> \x60\x60\x60chart title=温度\n> ${JSON.stringify(chart)}\n> \x60\x60\x60\n\n\x60\x60\x60chart\n${JSON.stringify(zero)}\n\x60\x60\x60\n\n[A5E03379753 · p. 1]`.replaceAll("\\x60", "`");
  const audit = await fixtures(page, false, { ...session, messages: [message({ content: answer })] });
  await page.route("**/api/v1/manuals/resolve?*", (route) => route.fulfill({ json: { items: [resolvedManual(manual),
    resolvedManual({ ...manual, id: "manual-2", edition: "2026" }), resolvedManual({ ...manual, id: "failed", status: "failed" })] } }));
  const selected: string[] = [];
  await page.route("**/api/v1/manuals/*/file", (route) => {
    selected.push(route.request().url());
    return route.fulfill({ contentType: "application/pdf", body: pdfFixture() });
  });
  await page.goto("/workspace?session=session-1");
  await expect(page.getByRole("img", { name: "温度 < 80" })).toBeVisible();
  await expect(page.getByRole("status").filter({ hasText: "本时段暂无可绘制" })).toBeVisible();
  await expect(page.locator(".report-chart-fallback")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /查看过程/ })).toHaveCount(0);
  await page.screenshot({ path: ".smoke/stage-g-charts.png", fullPage: true });
  await page.getByRole("button", { name: "[A5E03379753 · p. 1]" }).click();
  await expect(page.locator('canvas[aria-label^="PDF 第"]')).toBeVisible();
  await page.getByRole("combobox", { name: "选择手册版次" }).click();
  await expect(page.getByRole("option")).toHaveCount(2);
  await page.getByRole("option", { name: /2026/ }).click();
  await expect.poll(() => selected.some((url) => url.includes("manual-2/file"))).toBe(true);
  await expect(page.locator('canvas[aria-label^="PDF 第"]')).toBeVisible();
  expect(audit.errors).toEqual([]);
});

test("Stage G zero-tool EOF keeps server settlement alive and refresh clears temporary state", async ({ page }) => {
  const audit = await fixtures(page, false, { ...session, messages: [] });
  await page.addInitScript(() => {
    const original = window.fetch;
    window.fetch = async (input, init) => {
      if (String(input).endsWith("/sessions/session-1/runs")) return new Response(new ReadableStream<Uint8Array>({ start(controller) {
        (window as unknown as { finish: () => void }).finish = () => {
          for (const [event, data] of [["run_start", { run_id: "eof", session_id: "session-1" }],
            ["text_delta", { run_id: "eof", turn: 1, delta: "# 已接收的结论" }]]) {
            controller.enqueue(new TextEncoder().encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
          }
          controller.close();
        };
      } }), { headers: { "Content-Type": "text/event-stream" } });
      return original(input, init);
    };
  });
  await page.goto("/workspace?session=session-1");
  await page.getByRole("textbox", { name: "诊断问题" }).fill("你好");
  await page.getByRole("button", { name: "目标设备" }).click();
  await expect(page.getByRole("button", { name: "由问题自动识别" })).toBeVisible();
  await page.getByRole("button", { name: "开始诊断" }).click();
  await expect(page.getByRole("button", { name: "停止生成" })).toBeEnabled();
  await expect(page.getByRole("complementary", { name: "分析规划" })).toHaveCount(0);
  await page.evaluate(() => (window as unknown as { finish: () => void }).finish());
  await expect(page.getByRole("alert")).toContainText("连接已断开");
  await expect(page.getByRole("heading", { name: "已接收的结论" })).toBeVisible();
  await expect(page.getByRole("button", { name: "由问题自动识别" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /查看过程/ })).toHaveCount(0);
  expect(audit.requests.some((r) => r.path.endsWith("/abort"))).toBe(false);
  audit.setSession({ ...session, messages: [message({ content: "服务端最终结算" })] });
  await page.getByRole("button", { name: "刷新会话结算状态" }).click();
  await expect(page.locator(".chat-messages")).toContainText("服务端最终结算");
  await expect(page.getByRole("heading", { name: "已接收的结论" })).toHaveCount(0);
  expect(audit.errors).toEqual([]);
});


test("Stage G secondary filters debounce and upload clears committed and pending filters once", async ({ page }) => {
  const audit = await fixtures(page);
  const requests: URL[] = [];
  page.on("request", (request) => { if (request.method() === "GET") requests.push(new URL(request.url())); });
  const listed = (path: string) => requests.filter((url) => url.pathname === `/api/v1/${path}`);
  await page.goto("/reports");
  await expect(page.getByRole("textbox", { name: "主故障码" })).toBeVisible();
  await page.clock.install();
  await page.clock.pauseAt(await page.evaluate(() => Date.now() + 100));
  const before = listed("diagnoses").length;
  await page.getByRole("textbox", { name: "主故障码" }).fill("F30002");
  await page.clock.runFor(249);
  expect(listed("diagnoses")).toHaveLength(before);
  await page.clock.runFor(1);
  await expect.poll(() => listed("diagnoses").length).toBe(before + 1);
  expect(listed("diagnoses").at(-1)!.searchParams.get("primary_code")).toBe("F30002");
  await page.getByRole("link", { name: "PDF 知识库" }).click();
  await expect(page.getByRole("textbox", { name: "设备系列筛选" })).toBeVisible();
  const start = listed("manuals").length;
  await page.getByRole("textbox", { name: "设备系列筛选" }).fill("G120");
  await page.clock.runFor(249);
  expect(listed("manuals")).toHaveLength(start);
  await page.clock.runFor(1);
  await expect.poll(() => listed("manuals").length).toBe(start + 1);
  await page.getByRole("textbox", { name: "搜索手册" }).fill("pending");
  await page.getByRole("textbox", { name: "设备系列筛选" }).fill("pending");
  await page.route("**/api/v1/manuals/upload", (route) => route.fulfill({ json: { manual_id: manual.id, manual } }));
  await page.getByRole("button", { name: "上传 PDF 手册" }).click();
  await expect(page.getByLabel("设备系列", { exact: true })).toHaveAttribute("placeholder", "SINAMICS G120");
  await page.getByLabel("选择 PDF 文件").setInputFiles({ name: "fixture.pdf", mimeType: "application/pdf", buffer: pdfFixture() });
  await page.getByLabel("文档编号", { exact: true }).fill("DOC");
  await page.getByLabel("版次", { exact: true }).fill("2026");
  await page.getByLabel("设备系列", { exact: true }).fill("SINAMICS G120");
  await page.getByLabel("控制单元", { exact: true }).fill("CU240E-2");
  await page.getByLabel("固件版本", { exact: true }).fill("V4.7 SP10");
  const priorUpload = listed("manuals").length;
  await page.getByRole("button", { name: "上传并构建索引" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect.poll(() => listed("manuals").length).toBe(priorUpload + 1);
  await page.clock.runFor(1000);
  expect(listed("manuals")).toHaveLength(priorUpload + 1);
  expect(listed("manuals").at(-1)!.searchParams.get("device_series")).toBeNull();
  expect(listed("manuals").at(-1)!.searchParams.get("q")).toBeNull();
  await expect(page.getByRole("textbox", { name: "设备系列筛选" })).toHaveValue("");
  expect(audit.errors).toEqual([]);
});

test("Stage G answer copy falls back without Clipboard API and exports registry aliases", async ({ page }) => {
  const audit = await fixtures(page, false, { ...session, messages: [message({ content: "# sim_normal 运行报告\n\n运行 2 h。[DOC · p1]" })] });
  await page.route("**/api/v1/telemetry/sources", (route) => route.fulfill({ json: { items: [{ table_name: "sim_normal", display_name: "压缩机组" }] } }));
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", { value: undefined });
    document.execCommand = () => { (window as unknown as { copiedText: string }).copiedText = (document.activeElement as HTMLTextAreaElement).value; return true; };
  });
  await page.goto("/workspace?session=session-1");
  await expect(page.getByRole("heading", { name: "压缩机组 运行报告" })).toBeVisible();
  await page.getByRole("button", { name: "复制回答" }).click();
  await expect(page.getByRole("button", { name: "已复制" })).toBeVisible();
  expect(await page.evaluate(() => (window as unknown as { copiedText: string }).copiedText)).toBe("# 压缩机组 运行报告\n\n运行 2 h。[DOC · p1]");
  const file = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出 Markdown" }).click();
  const download = await file;
  expect(download.suggestedFilename()).toMatch(/^TuAgent-\d{4}-\d{2}-\d{2}-压缩机组 运行报告\.md$/);
  const stream = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream!) chunks.push(chunk);
  expect(Buffer.concat(chunks).toString("utf8")).toBe("# 压缩机组 运行报告\n\n运行 2 h。[DOC · p1]");
  expect(audit.errors).toEqual([]);
});

for (const width of [1280, 390]) {
  test(`v5.0 guest routes and read-only controls at ${width}px`, async ({ page }) => {
    await fixtures(page, false, session, "guest");
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/reports");
    await expect(page).toHaveURL(/workspace/);
    await expect(page.getByText(/当前为游客只读账号/)).toBeVisible();
    await expect(page.getByRole("button", { name: /事件次数查询/ })).toBeVisible();
    await expect(page.getByRole("button", { name: /近一周运行状态报告/ })).toHaveCount(0);
    await page.keyboard.press("Control+k");
    await expect(page.getByRole("dialog")).toBeVisible();
    await expect(page.getByRole("option", { name: /诊断报告库|管理后台/ })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await page.goto("/manuals");
    await expect(page.getByRole("heading", { name: "PDF 知识库" })).toBeVisible();
    await expect(page.getByRole("button", { name: /上传 PDF 手册|重建 |删除 / })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });

  test(`v5.0 assigns and revokes engineer devices at ${width}px`, async ({ page }) => {
    const audit = await fixtures(page, true);
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/admin");
    const row = page.getByRole("row").filter({ hasText: "其他工程师" });
    await expect(row.getByText("未分配")).toBeVisible();
    for (const checked of [true, false]) {
      await row.getByRole("button", { name: "为 colleague 分配设备" }).click();
      const dialog = page.getByRole("dialog", { name: "为 colleague 分配设备" });
      await dialog.getByRole("checkbox", { name: /DEV-03/ }).setChecked(checked);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await dialog.getByRole("button", { name: "保存分配" }).click();
      await expect(dialog).toHaveCount(0);
      await expect(row.getByText(checked ? "3# 变频电机" : "未分配")).toBeVisible();
    }
    expect(audit.errors).toEqual([]);
  });
}

test("v5.0 unassigned engineer can ask manual questions without device reads", async ({ page }) => {
  const audit = await fixtures(page, false, session, "engineer", []);
  await page.goto("/monitor?device=sim_normal");
  await expect(page.getByRole("heading", { name: "暂未分配负责设备" })).toBeVisible();
  expect(audit.requests.filter((r) => /telemetry\/sources\/.+\/(health|series|events)/.test(r.path))).toHaveLength(0);
  await page.goto("/workspace");
  await expect(page.getByRole("heading", { name: "暂未分配负责设备" })).toBeVisible();
  await expect(page.getByRole("button", { name: /故障码查询/ })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "查询问题" })).toBeEditable();
});

for (const width of [1280, 390]) {
  test(`v5.2.1 single standby switch and Alt+V return to standby during the run at ${width}px`, async ({ page }) => {
    const audit = await fixtures(page);
    const uploads = await mockVoice(page, "查询 F30002");
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/sessions/*/runs", async route => { await gate; await route.fallback(); });
    await page.setViewportSize({ width, height: 840 });
    await page.goto("/workspace?session=session-1");
    const toggle = page.getByRole("button", { name: "语音待命" });
    await expect(page.locator(".voice-control button")).toHaveCount(1);
    await page.keyboard.press("Alt+v");
    await expect(toggle).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByRole("region", { name: "语音助手" })).toBeVisible();
    await Promise.all([playTestUtterance(page), expect(page.getByRole("meter")).not.toHaveAttribute("value", "0")]);
    const posted = page.waitForRequest(req => req.url().endsWith("/runs"));
    await page.keyboard.press("Alt+v");
    expect((await posted).postDataJSON()).toEqual({ prompt: "查询 F30002" });
    await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
    await expect(page.locator(".voice-overlay")).toBeHidden();
    await expect(page.getByRole("button", { name: "停止生成" })).toBeVisible();
    await page.screenshot({ path: `../docs/evidence/v5.1-web-voice/images/v521-standby-${width}.png` });
    // The conversation still owns the in-flight run; newer voice input remains editable on settlement.
    await page.keyboard.press("Alt+v");
    await Promise.all([playTestUtterance(page), expect(page.getByRole("meter")).not.toHaveAttribute("value", "0")]);
    await page.keyboard.press("Alt+v");
    await expect.poll(uploads).toBe(2);
    await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
    release();
    await expect(page.getByRole("button", { name: "停止生成" })).toHaveCount(0);
    await expect(page.getByRole("textbox", { name: "诊断问题" })).toHaveValue("查询 F30002");
    expect(audit.requests.filter(req => req.path.endsWith("/runs"))).toHaveLength(1);
    await page.keyboard.press("Alt+v");
    await page.getByRole("button", { name: "取消语音输入" }).click();
    await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
    await toggle.click();
    await page.evaluate(() => window.dispatchEvent(new Event("voice-test-tracks")));
    await expect(page.locator("body")).toHaveAttribute("data-live-tracks", "0");
    expect(audit.errors).toEqual([]);
  });
}

test("guest submits a locally detected wake phrase without invoking either TTS provider", async ({ page }) => {
  const audit = await fixtures(page, false, { ...session, messages: [] }, "guest");
  const uploads = await mockVoice(page, "你好小图，生成运行报告");
  const reply = "当前游客账号可查询设备统计，请联系管理员开通运行报告权限。";
  await page.route("**/api/v1/voice/config", (route) => route.fulfill({ json: {
    enabled: true, asr_available: true, kws_mode: "server_asr", tts_mode: "server", max_audio_bytes: 1048576, wake_words: ["你好小图"],
  } }));
  // Exercise the production Worker protocol with a deterministic Sherpa API double.
  await page.context().route("**/voice/kws/keywords.txt", (r) => r.fulfill({ body: "n ǐ h ǎo x iǎo t ú @你好小图" }));
  await page.context().route("**/voice/kws/sherpa-onnx-kws.js", (r) => r.fulfill({ contentType: "text/javascript", body:
    "function createKws() { return { handle: 1, createStream: () => ({acceptWaveform(){},inputFinished(){},free(){}}), isReady: () => true, decode(){}, getResult: () => ({keyword:'你好小图'}) }; }" }));
  await page.context().route("**/voice/kws/sherpa-onnx-wasm-kws-main.js", (r) => r.fulfill({ contentType: "text/javascript", body: "self.Module.onRuntimeInitialized();" }));
  await page.route("**/api/v1/sessions/session-1/runs", (r) => {
    expect(r.request().postDataJSON()).toEqual({ prompt: "生成运行报告" });
    return r.fulfill({ contentType: "text/event-stream", body: [
      ["run_start", { session_id: "session-1" }], ["text_delta", { turn: 1, delta: reply }],
      ["run_end", { status: "completed", can_continue: false }],
    ].map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify({ run_id: "guest-voice", ...data as object })}\n\n`).join("") });
  });
  let syntheses = 0;
  page.on("request", req => { if (req.url().endsWith("/voice/tts")) syntheses++; });
  const run = page.waitForResponse(resp => resp.url().endsWith("/runs"));
  await page.goto("/workspace?session=session-1");
  await page.getByRole("button", { name: "语音待命" }).click();
  await expect(page.getByText("待命中 · 本地唤醒")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("voice-test-tone")));
  await run;
  await expect(page.getByRole("button", { name: "停止生成" })).toHaveCount(0);
  await expect(page.getByText("待命中 · 本地唤醒")).toBeVisible();
  expect(uploads()).toBe(1); expect(syntheses).toBe(0);
  expect(await page.locator("body").getAttribute("data-spoken")).toBeNull();
  expect(audit.errors).toEqual([]);
});

test("Alt+V opens once while configuration is pending and the switch cancels startup", async ({ page }) => {
  await fixtures(page);
  const uploads = await mockVoice(page, "查询 F30002");
  let allowConfig!: () => void;
  const pending = new Promise<void>((resolve) => { allowConfig = resolve; });
  await page.route("**/api/v1/voice/config", async route => { await pending; await route.fallback(); }, { times: 1 });
  await page.goto("/workspace");
  await page.getByRole("textbox", { name: "诊断问题" }).press("Alt+v");
  await expect(page.getByText("正在准备麦克风…")).toBeVisible();
  await page.keyboard.press("Alt+v");
  const toggle = page.getByRole("button", { name: "语音待命" });
  await toggle.click(); allowConfig();
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await toggle.click();
  await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
  expect(uploads()).toBe(0);
});

test("voice input shows mic level, pending recognition, empty result and standby miss", async ({ page }) => {
  const audit = await fixtures(page);
  await mockVoice(page, "车间背景");
  let finishAsr!: () => void;
  const pending = new Promise<void>((resolve) => { finishAsr = resolve; });
  await page.route("**/api/v1/voice/asr", async (route) => {
    await pending;
    await route.fulfill({ json: { text: "" } });
  }, { times: 1 });
  await page.goto("/workspace");
  await page.getByRole("textbox", { name: "诊断问题" }).press("Alt+v");
  const meter = page.getByRole("meter", { name: "麦克风输入电平" });
  await expect(meter).toHaveAttribute("value", "0");
  await Promise.all([playTestUtterance(page), expect(meter).not.toHaveAttribute("value", "0")]);
  await page.getByRole("button", { name: "结束收音并发送" }).click();
  await expect(page.getByText("识别中…", { exact: true })).toBeVisible();
  finishAsr();
  await expect(page.getByRole("alert")).toHaveText("未识别到有效语音，请检查麦克风输入或靠近麦克风重试");

  await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("voice-test-tone")));
  const miss = page.getByText("已听到「车间背景」，未命中唤醒词");
  await expect(miss).toBeVisible();
  await expect(miss).toBeHidden();
  await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
  expect(audit.requests.filter((r) => r.path.endsWith("/runs"))).toHaveLength(0);
});


for (const width of [1280, 390]) {
  test(`V3 streaming wake captures the next command at ${width}px`, async ({ page }) => {
    const audit = await fixtures(page);
    const uploads = await mockVoice(page, "你好小图，查询电压");
    await page.setViewportSize({ width, height: 840 });
    await page.route("**/api/v1/voice/config", (r) => r.fulfill({ json: {
      enabled: true, asr_available: true, asr_provider: "local_sherpa", kws_mode: "server_ws",
      tts_mode: "disabled", wake_words: ["你好小图", "小图小图"], max_audio_bytes: 1048576,
    } }));
    await page.route("**/voice/wake/ticket", r => r.fulfill({ json: { ticket: "fixture-ticket" } }));
    let probes = 0;
    page.on("request", req => { if (req.url().endsWith("/voice/kws/keywords.txt")) probes++; });
    let frames = 0, resets = 0;
    let wake!: () => void;
    await page.routeWebSocket("**/voice/wake/ws?ticket=fixture-ticket", ws => {
      wake = () => ws.send(JSON.stringify({ type: "wake", keyword: "你好小图" }));
      ws.onMessage(msg => {
        if (typeof msg === "string") { if (JSON.parse(msg).type === "reset") resets++; }
        else { expect(msg.byteLength).toBe(3200); frames++; }
      });
      ws.send(JSON.stringify({ type: "ready" }));
    });
    await page.goto("/workspace?session=session-1");
    const overlay = page.locator(".voice-overlay"), island = page.getByRole("region", { name: "语音助手" });
    await expect(overlay).toBeHidden();
    await page.getByRole("button", { name: "语音待命" }).click();
    await expect(page.getByText("待命中 · 实时唤醒")).toBeVisible();
    await expect.poll(() => frames).toBeGreaterThan(1);
    expect(uploads()).toBe(0);
    await expect(overlay).toBeHidden();
    wake();
    await expect(overlay).toHaveAttribute("data-state", "LISTENING");
    await expect(island).toBeVisible();
    await expect(overlay.locator("[data-wake-pulse]")).toBeVisible();
    await expect.poll(() => resets).toBeGreaterThan(0);
    expect(await overlay.evaluate(el => getComputedStyle(el).pointerEvents)).toBe("none");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    const box = (await island.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    const send = (await page.getByRole("button", { name: "开始诊断" }).boundingBox())!;
    expect(send.y + send.height).toBeLessThanOrEqual(box.y);
    await page.screenshot({ path: `../docs/evidence/v5.1-web-voice/images/v521-stream-wake-${width}.png` });
    await page.emulateMedia({ reducedMotion: "reduce" });
    expect(await overlay.locator(".voice-edges").evaluate(el => getComputedStyle(el).animationName)).toBe("none");
    const posted = page.waitForRequest(req => req.url().endsWith("/runs"));
    await page.evaluate(() => window.dispatchEvent(new Event("voice-test-tone")));
    expect((await posted).postDataJSON()).toEqual({ prompt: "查询电压" });
    await expect(page.getByText("待命中 · 实时唤醒")).toBeVisible();
    await expect(overlay).toBeHidden();
    expect(probes).toBe(0);
    expect(uploads()).toBe(1);
    expect(audit.requests.filter(r => r.path.endsWith("/runs"))).toHaveLength(1);
    expect(audit.errors).toEqual([]);
  });
}

for (const width of [1280, 390]) {
  test(`Stage U2 shows the lab identity, anchored tooltip and authenticated baseline page 905 at ${width}px`, async ({ page }) => {
    const doc = "A5E33839529", citation = `[${doc} · P905]`;
    const path = "/manuals/baseline/" + "b".repeat(64) + "/file";
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    const audit = await fixtures(page, false, { ...session, messages: [message({ content: `请核对引用原文。\n\n${citation}` })] });
    await page.route("**/api/v1/manuals/resolve?*", (route) => {
      expect(new URL(route.request().url()).searchParams.get("document_number")).toBe(doc);
      expect(route.request().headers().authorization).toBe("Bearer old-access");
      return route.fulfill({ json: { items: [{ ...resolvedManual(manual), document_number: doc, canonical_document_number: doc,
        canonical_edition: "02/2023", edition: "02/2023", source: "baseline", matched_by: "baseline",
        scope: "global", file_path: path, id: "baseline:" + "b".repeat(16) }] } });
    });
    const capture = async (view: string) => {
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBe(0);
      await page.screenshot({ animations: "disabled", path: `../docs/evidence/v5.4-ux-citation-branding/${view}-${width}.png` });
    };
    await page.goto("/workspace");
    await expect(page).toHaveTitle("TuAgent · MSPIC 工业诊断工作台");
    await expect(page.locator(".draft-title")).toHaveText("新对话MSPIC");
    await expect(page.locator(".empty-brand")).toHaveText("SZTU · MSPIC LAB");
    const brand = page.getByRole("link", { name: "TuAgent" });
    await expect.poll(() => brand.locator("img").evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(908);
    await expect(page.locator(".app-sidebar [title]")).toHaveCount(0);
    await capture("workspace");
    await brand.hover();
    const tip = page.getByRole("tooltip", { name: "TuAgent · MSPIC 实验室" });
    await expect(tip).toHaveAttribute("data-side", width === 390 ? "bottom" : "right");
    const surface = await tip.evaluate((el) => {
      const sample = document.createElement("span");
      sample.style.backgroundColor = "color-mix(in oklch, var(--bg-surface) 95%, var(--accent-soft))";
      el.appendChild(sample);
      const expected = getComputedStyle(sample).backgroundColor;
      sample.remove();
      const actual = getComputedStyle(el).backgroundColor;
      const ctx = document.createElement("canvas").getContext("2d")!;
      ctx.fillStyle = actual;
      ctx.fillRect(0, 0, 1, 1);
      return { actual, expected, rgb: Array.from(ctx.getImageData(0, 0, 1, 1).data).slice(0, 3) };
    });
    expect(surface.actual).toBe(surface.expected);
    expect(Math.min(...surface.rgb)).toBeGreaterThan(245);
    const box = await tip.boundingBox();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width);
    await capture("tooltip");
    await page.keyboard.press("Escape");
    await expect(tip).toHaveCount(0);
    await page.goto("/workspace?session=session-1");
    await page.getByRole("button", { name: citation, exact: true }).click();
    const dialog = page.getByRole("dialog", { name: "手册原文溯源" });
    await expect(dialog.getByText("内置基线原件")).toBeVisible();
    await expect(dialog.getByText("版次 02/2023 · 第 905 页")).toBeVisible();
    const canvas = dialog.locator('canvas[aria-label="PDF 第 905 页"]');
    // Wait for painted text, not just the canvas element created before loading.
    await expect.poll(() => canvas.evaluate((el: HTMLCanvasElement) => el.width >= 612 &&
      el.getContext("2d")!.getImageData(0, 0, el.width, 200).data.some((value, i, data) =>
        i % 4 === 0 && value < 100 && data[i + 3] === 255))).toBe(true);
    expect(audit.requests.some((request) => request.path === path)).toBe(true);
    expect(audit.ranges).toContain("bytes=0-0");
    await expect(dialog.getByLabel("PDF 页码")).toHaveValue("905");
    await expect(dialog.getByText("该引用尚无可预览的在线原件")).toHaveCount(0);
    await expect(dialog.getByText("/ 942", { exact: true })).toBeVisible();
    await capture("citation");
    await dialog.getByRole("button", { name: "下一页" }).click();
    await expect(dialog.getByLabel("PDF 页码")).toHaveValue("906");
    expect(audit.errors).toEqual([]);
  });
}

test("paged history preserves reading position, draft and citation while settlement appends once", async ({ page }) => {
  const audit = await fixtures(page);
  const turns = Array.from({ length: 20 }, (_, index) => {
    const n = index + 1;
    return [
      message({ id: 2*n-1, seq_no: 2*n-1, role: "user", run_id: "r"+n, content: "问题 " + n }),
      message({ id: 2*n, seq_no: 2*n, run_id: "r"+n, content: n === 1 ? "[A5E03379753 · P2]" : "回答 " + n }),
    ];
  });
  const reads: string[] = [];
  await page.route(/\/api\/v1\/sessions\/session-1\?/, (route) => {
    const q = new URL(route.request().url()).searchParams;
    reads.push(q.toString());
    const older = q.has("before"), after = q.has("after");
    const messages = after ? [
      message({ id: 41, seq_no: 41, role: "user", content: "新的问题" }),
      message({ id: 42, seq_no: 42, content: "持久化回答" }),
    ] : (older ? turns.slice(0,10) : turns.slice(10)).flat();
    return route.fulfill({ json: { ...session, messages, message_count: after ? 42 : 40, replaced: false,
      older_cursor: older || after ? null : "21:r11", latest_cursor: older ? null : after ? "42:run-1" : "40:r20" } });
  });
  await page.goto("/workspace?session=session-1");
  const chat = page.locator(".chat-messages");
  const prompt = page.getByRole("textbox", { name: "诊断问题" });
  await prompt.fill("新的问题");
  await expect(chat.locator(".message.user")).toHaveCount(10);
  await chat.evaluate(el => { el.scrollTop = 0; });
  const y = () => chat.getByText("问题 11", { exact: true }).evaluate(el => el.getBoundingClientRect().top);
  const before = await y();
  await page.getByText("加载更早的消息").click();
  await expect(chat.locator(".message.user")).toHaveCount(20);
  expect(Math.abs((await y()) - before)).toBeLessThan(2);
  await expect(prompt).toHaveValue("新的问题");
  await chat.getByRole("button", { name: "[A5E03379753 · P2]" }).click();
  await expect(page.getByRole("dialog", { name: "手册原文溯源" })).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "开始诊断" }).click();
  await expect(chat.getByText("持久化回答")).toHaveCount(1);
  await expect(chat.locator(".message.user")).toHaveCount(21);
  expect(reads).toEqual(["turns=10", "turns=10&before=21%3Ar11", "turns=10&after=40%3Ar20"]);
  expect(audit.errors).toEqual([]);
});

test("continue without opening earlier pages and manually confirm a disconnected stream", async ({ page }) => {
  const audit = await fixtures(page);
  const queries: string[] = [];
  await page.route(/\/api\/v1\/sessions\/session-1\?/, route => {
    const q = new URL(route.request().url()).searchParams;
    queries.push(q.toString());
    const newer = q.has("after");
    if (queries.length === 2) return route.fulfill({ json: {
      ...session, message_count: 51, replaced: false, older_cursor: null, latest_cursor: "51:r", messages: [],
    } });
    return route.fulfill({ json: {
      ...session, message_count: newer ? 52 : 51, replaced: false, older_cursor: newer ? null : "51:r",
      latest_cursor: newer ? "52:resume" : "51:r",
      messages: [newer ? message({ id: 52, seq_no: 52, run_id: "resume", content: "续跑已完成" }) :
        message({ id: 51, seq_no: 51, role: "user", run_id: "r", content: "上次问题" })],
    } });
  });
  await page.route("**/runs/resume/trace", route => route.fulfill({
    json: { run_id: "resume", session_id: session.id, status: "running" },
  }));
  await page.route("**/sessions/session-1/continue", route => route.fulfill({
    contentType: "text/event-stream",
    body: 'event: run_start\ndata: {"run_id":"resume","session_id":"session-1"}\n\n',
  }));
  await page.goto("/workspace?session=session-1");
  await page.getByText("继续生成").click();
  await page.getByRole("button", { name: "刷新会话结算状态" }).click();
  await expect(page.getByText("续跑已完成")).toHaveCount(1);
  await expect(page.locator(".chat-messages").getByText("上次问题")).toHaveCount(1);
  await expect(page.getByText("继续生成")).toHaveCount(0);
  await expect(page.getByText("加载更早的消息")).toHaveCount(1);
  expect(queries).toEqual(["turns=10", "turns=10&after=51%3Ar", "turns=10&after=51%3Ar"]);
  expect(audit.errors).toEqual([]);
});

test.describe("009 run recovery", () => {
  const prompt = "核对运行状态";
  const rows = [
    message({ role: "user", content: prompt }),
    message({ id: 2, seq_no: 2, tool_calls_json: [{ id: "t", name: "query_telemetry", arguments: "{}" }] }),
    message({ id: 3, seq_no: 3, role: "tool_result", tool_call_id: "t", content: "ok" }),
    message({ id: 4, seq_no: 4, content: "历史最终回答" }),
  ];
  const frame = (event: string, data: object) =>
    `event: ${event}\ndata: ${JSON.stringify({ run_id: "run-1", ...data })}\n\n`;
  const start = frame("run_start", { session_id: session.id });
  const end = frame("run_end", { status: "completed", can_continue: false });
  const delta = frame("text_delta", { turn: 2, delta: "历史最终回答" });
  const contentType = "text/event-stream";
  const input = (page: Page) => page.getByRole("textbox", { name: "诊断问题" });
  const chat = (page: Page) => page.locator(".chat-messages");
  async function ask(page: Page) {
    await input(page).fill(prompt);
    await page.getByRole("button", { name: "开始诊断" }).click();
  }

  test("no first frame, same-key replay over merged history, same text as new, and reload", async ({ page }) => {
    const audit = await fixtures(page);
    const keys: string[] = [], reads: string[] = [];
    await page.route(/\/api\/v1\/sessions\/session-1\?/, route => {
      const after = new URL(route.request().url()).searchParams.get("after");
      reads.push(after ?? "");
      const saved = keys.length > 0;
      return route.fulfill({ json: {
        ...session, replaced: false, older_cursor: null, latest_cursor: saved ? "4:run-1" : null,
        message_count: saved ? 4 : 0, messages: saved && !after ? rows : [],
      } });
    });
    await page.route("**/sessions/session-1/runs", route => {
      const request = route.request();
      keys.push(request.headers()["idempotency-key"]);
      expect(request.postDataJSON()).toEqual({ prompt });
      if (keys.length !== 2) return route.abort("failed");
      return route.fulfill({ contentType, body: frame("run_start", { session_id: session.id, replayed: true }) +
        delta + frame("diagnosis_record", { record_id: "record-1" }) + end });
    });
    await page.goto("/workspace?session=session-1");
    await ask(page);
    await expect(chat(page).getByText(/尚未确认/)).toBeVisible();
    await expect(chat(page).getByText(/可能首次执行/)).toBeVisible();
    expect(keys).toHaveLength(1);
    expect(keys[0]).toMatch(/^[!-~]{1,128}$/);
    for (const phase of ["before", "after"]) {
      if (phase === "after") {
        await input(page).fill("下一问草稿");
        await page.getByText("重试原请求").click();
        await expect(page.getByText("重试原请求")).toHaveCount(0);
        await expect(input(page)).toBeEnabled();
        await expect(input(page)).toHaveValue("下一问草稿");
      }
      await expect(chat(page).locator(".message.user")).toHaveCount(1);
      await expect(chat(page).locator(".message.assistant")).toHaveCount(1);
      await expect(chat(page).getByText("历史最终回答", { exact: true })).toHaveCount(1);
      await chat(page).getByRole("button", { name: /查看过程/ }).click();
      await expect(page.getByText("工具记录 · 1 次调用")).toBeVisible();
      await expect(page.locator(".plan-records li")).toHaveCount(1);
      await page.getByRole("button", { name: "关闭分析规划" }).click();
    }
    expect(keys).toEqual([keys[0], keys[0]]);
    expect(reads).toEqual(["", "", "4:run-1"]);
    await ask(page);
    await expect(page.getByText("重试原请求")).toBeVisible();
    expect(keys[2]).not.toBe(keys[0]);
    await page.reload();
    await expect(chat(page).getByText("历史最终回答")).toHaveCount(1);
    await expect(page.getByText("重试原请求")).toHaveCount(0);
    expect(keys).toHaveLength(3);
    expect(audit.errors).toEqual([]);
  });

  for (const fault of ["partial", "missing end", "history unavailable"]) {
    test(fault + " uses only reads for confirmation", async ({ page }) => {
      const audit = await fixtures(page);
      let reads = 0, posts = 0;
      await page.route(/\/api\/v1\/sessions\/session-1\?/, route => {
        reads++;
        if (reads === 2 && fault === "history unavailable") return route.fulfill({ status: 503, json: {} });
        const saved = reads > 2 || (reads === 2 && fault === "missing end");
        return route.fulfill({ json: { ...session, messages: saved ? rows : [], older_cursor: null,
          latest_cursor: saved ? "4:run-1" : null, replaced: false } });
      });
      await page.route("**/runs/run-1/trace", route => route.fulfill({
        json: { run_id: "run-1", session_id: session.id, status: "running" },
      }));
      await page.route("**/sessions/session-1/runs", route => {
        posts++;
        const body = fault === "history unavailable" ? start + delta + end :
          start + frame("text_delta", { turn: 2, delta: "流式片段" });
        return route.fulfill({ contentType, body });
      });
      await page.goto("/workspace?session=session-1");
      await ask(page);
      if (fault !== "missing end") {
        await expect(chat(page).getByRole("alert")).toContainText(fault === "partial" ? "仍在运行" : "已完成，历史刷新失败");
        await expect(chat(page)).toContainText(fault === "partial" ? "流式片段" : "历史最终回答");
        await expect(page.getByText("重试原请求")).toHaveCount(0);
        await input(page).fill("保留新草稿");
        await page.getByRole("button", { name: "刷新会话结算状态" }).click();
        await expect(input(page)).toBeEnabled();
        await expect(input(page)).toHaveValue("保留新草稿");
      }
      await expect(chat(page).getByText("历史最终回答", { exact: true })).toHaveCount(1);
      await expect(chat(page)).not.toContainText("流式片段");
      await expect(chat(page).locator(".message.assistant")).toHaveCount(1);
      expect(reads).toBe(fault === "missing end" ? 2 : 3);
      expect(posts).toBe(1);
      expect(audit.requests.some(r => r.path.endsWith("/abort"))).toBe(false);
      expect(audit.errors).toEqual([]);
    });
  }
});

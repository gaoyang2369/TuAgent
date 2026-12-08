import { test, expect, type Page } from "@playwright/test";
import { mockVoice } from "./voiceFixture";
import { tokens } from "../src/test/fixtures";
import { monitorEvents, monitorHealth, monitorOverview, monitorSeries } from "../src/test/monitorFixtures";
import { MONITOR_DEVICES } from "../src/lib/telemetrySignals";
import type { SessionDetail } from "../src/api/types";

async function fixture(page: Page) {
  const errors: string[] = [], calls: { path: string; start: number; end: number; fields: string | null; maxPoints: number }[] = [];
  let created = 0, sends = 0;
  let session = { id: "monitor-session", title: "设备诊断", default_source: MONITOR_DEVICES[2], default_window_mode: "none", default_last_seconds: null, default_start_ms: null, default_end_ms: null, manual_scope: "all", messages: [], diagnosis_records: [], message_count: 0, total_tokens: 0 } as unknown as SessionDetail;
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript((value) => sessionStorage.setItem("tuagent-auth", JSON.stringify({ state: value, version: 0 })), { accessToken: tokens.access_token, refreshToken: tokens.refresh_token, user: tokens.user });
  await page.route("**/api/v1/**", async (route) => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname.replace("/api/v1", "");
    const start = Number(url.searchParams.get("start_ms")), end = Number(url.searchParams.get("end_ms"));
    const fields = url.searchParams.get("fields");
    const maxPoints = Number(url.searchParams.get("max_points"));
    calls.push({ path, start, end, fields, maxPoints });
    expect(request.headers().authorization).toBe(`Bearer ${tokens.access_token}`);
    const send = (value: unknown) => route.fulfill({ json: value });
    if (path === "/users/me") return send({ ...tokens.user, stats: { session_count: 1, diagnosis_record_count: 0, private_manual_count: 0 } });
    if (path === "/telemetry/overview") return send(monitorOverview(Date.now()));
    if (path === "/telemetry/sources") return send({ items: monitorOverview().items.map((item) => ({ ...item, profile_version: "g120_sim_v1", description: "模拟原始描述不得显示" })) });
    const table = path.split("/")[3];
    if (path.endsWith("/series")) return send(monitorSeries(table, start, end, fields!.split(","), maxPoints));
    if (path.endsWith("/events")) { expect(url.searchParams.get("code_field")).toBe("all"); return send(monitorEvents(table, start, end)); }
    if (path.endsWith("/health")) return send(monitorHealth(start, end));
    if (path === "/sessions" && request.method() === "POST") { created++; session = { ...session, ...request.postDataJSON() }; return send(session); }
    if (path === "/sessions") return send({ items: [session], total: 1, page: 1, page_size: 20 });
    if (path === "/sessions/monitor-session") return send(session);
    if (path.endsWith("/runs")) sends++;
    return route.fulfill({ status: 204 });
  });
  return { errors, calls, created: () => created, sends: () => sends };
}

for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) {
  test(`Stage I monitor ${viewport.width} renders, focuses and prefills a diagnosis`, async ({ page }) => {
    const audit = await fixture(page);
    await page.setViewportSize(viewport);
    await page.goto(`/monitor?device=${MONITOR_DEVICES[2]}&window=1h`);
    const wave = page.getByRole("img", { name: "实时双联波形" });
    await expect(wave.locator("canvas")).toBeVisible();
    await expect(page.getByRole("button", { name: "选择 3# 变频电机" })).toHaveAttribute("aria-pressed", "true");
    if (viewport.width === 1280) {
      for (const selector of [".monitor-device-heading strong", ".monitor-device-heading .monitor-state"]) {
        const tops = await page.locator(selector).evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().top));
        expect(tops).toHaveLength(4);
        expect(Math.max(...tops) - Math.min(...tops)).toBeLessThanOrEqual(1);
      }
    }
    await expect(page.getByLabel("设备有活跃故障")).toBeVisible();
    await expect(page.locator("body")).not.toContainText(/sim_|模拟|仿真/);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.getByRole("button", { name: "热态负载", exact: true }).click();
    await expect.poll(() => audit.calls.some((call) => call.fields?.includes("air_intake_temp"))).toBe(true);
    await page.getByRole("button", { name: "综合核心", exact: true }).click();
    await wave.scrollIntoViewIfNeeded();
    // Actual canvas tooltip must expose the active fault before numeric values.
    const box = (await wave.boundingBox())!;
    await wave.hover({ position: { x: 60 + (box.width - 115) * 0.7, y: 160 } });
    await expect(wave).toContainText("F30002");
    await page.mouse.move(0, 0);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: `../docs/evidence/v3.2-realtime-monitor/images/realtime-monitor-${viewport.width === 1280 ? "desktop" : "mobile"}.png`, fullPage: true });
    await page.getByRole("button", { name: "选择 2# 变频电机" }).click();
    await expect(page.getByRole("button", { name: "选择 2# 变频电机" })).toHaveAttribute("aria-pressed", "true");
    await page.getByRole("button", { name: "15m", exact: true }).click();
    await expect.poll(() => audit.calls.some((call) => call.path.includes(MONITOR_DEVICES[1]) && call.end - call.start === 900000)).toBe(true);
    await page.getByRole("button", { name: "定位波形", exact: true }).first().click();
    await expect(page.getByRole("button", { name: "恢复实时" })).toBeVisible();
    await page.locator(".monitor-signals summary").click();
    await expect(page.locator(".monitor-signals tbody tr:not(.monitor-group)")).toHaveCount(21);
    await expect(page.locator(".monitor-signals")).toContainText("运行 · 含警告位 (695)");
    await expect(page.locator(".monitor-signals")).not.toContainText("-200");
    const runtime = page.locator(".monitor-signals tr").filter({ hasText: "system_run_time" });
    await expect(runtime.locator("td").last()).toHaveText("—");
    await expect(runtime.locator("td").first()).toHaveAttribute("title", "612480 s");
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.locator(".monitor-event").first().getByRole("button", { name: "AI 诊断" }).click();
    const input = page.getByRole("textbox", { name: "诊断问题" });
    await expect(input).toBeFocused(); await expect(input).toHaveValue(/2# 变频电机.*F30002/);
    expect(audit.created()).toBe(1); expect(audit.sends()).toBe(0);
    await expect.poll(() => page.evaluate(() => history.state.usr)).toBeNull();
    await page.getByRole("link", { name: "查看实时数据" }).click();
    await expect(page).toHaveURL(new RegExp(`/monitor\\?device=${MONITOR_DEVICES[1]}`));
    await expect(page.getByRole("button", { name: "选择 2# 变频电机" })).toHaveAttribute("aria-pressed", "true");
    expect(audit.errors).toEqual([]);
  });
  test(`P0/P1 custom signals ${viewport.width} stay compact and replace series without rescanning`, async ({ page }) => {
    const audit = await fixture(page);
    await page.setViewportSize(viewport);
    await page.goto(`/monitor?device=${MONITOR_DEVICES[2]}&window=1h`);
    const chart = page.getByRole("img", { name: "实时双联波形" });
    await expect(chart.locator("canvas")).toBeVisible();
    await page.getByRole("button", { name: "暂停实时" }).click();
    const summaryCount = () => audit.calls.filter((call) => /\/(health|events)$/.test(call.path)).length;
    const before = summaryCount(), canvas = await chart.locator("canvas").elementHandle();
    await page.getByRole("button", { name: "热态负载", exact: true }).click();
    await expect.poll(() => audit.calls.at(-1)?.fields).toContain("air_intake_temp");
    await expect(page.getByText("正在刷新…", { exact: true })).not.toBeVisible();
    expect(summaryCount()).toBe(before);
    expect(await canvas!.evaluate((node) => node.isConnected)).toBe(true);
    await page.getByRole("button", { name: "自定义信号" }).click();
    const popover = page.locator(".monitor-custom");
    await expect(popover).toBeVisible();
    await expect(page.locator(".ui-popover")).toHaveCSS("opacity", "1");
    expect(await popover.locator("label").first().evaluate((node) => getComputedStyle(node).flexDirection)).toBe("row");
    const cells = await popover.locator("fieldset").first().locator("label").evaluateAll((nodes) => nodes.slice(0, 3).map((node) => ({ x: node.getBoundingClientRect().x, y: node.getBoundingClientRect().y })));
    expect(cells[0].y).toBe(cells[1].y); expect(cells[1].x).toBeGreaterThan(cells[0].x); expect(cells[2].x).toBe(cells[0].x);
    const box = (await popover.boundingBox())!;
    expect(box.height).toBeLessThanOrEqual(Math.min(420, viewport.height * 0.7));
    expect(box.y).toBeGreaterThanOrEqual(0); expect(box.y + box.height).toBeLessThanOrEqual(viewport.height);
    expect(await popover.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
    await page.screenshot({ path: `../docs/evidence/v3.2-realtime-monitor/images/realtime-monitor-custom-${viewport.width === 1280 ? "desktop" : "mobile"}.png` });
    for (const label of ["实际转速", "实际电流", "电机温度"]) await popover.getByRole("checkbox", { name: label, exact: true }).uncheck();
    await expect(popover.getByRole("checkbox", { checked: true })).toHaveCount(1);
    await expect(popover.getByRole("checkbox", { name: "直流母线电压", exact: true })).toBeDisabled();
    await expect.poll(() => audit.calls.at(-1)?.fields).toBe("dc_voltage,status");
    await page.keyboard.press("Escape");
    await expect(chart.locator("canvas")).toBeVisible();
    expect(summaryCount()).toBe(before); expect(await canvas!.evaluate((node) => node.isConnected)).toBe(true);
    await page.getByRole("button", { name: "定位波形", exact: true }).first().click();
    await expect(page.getByRole("button", { name: "返回 1h 总览" })).toBeVisible();
    await expect.poll(() => audit.calls.some((call) => call.maxPoints === 2000)).toBe(true);
    await expect(page.locator(".monitor-chart-footer")).not.toContainText("已降采样");
    await page.getByRole("button", { name: "返回 1h 总览" }).click();
    await expect(page.locator(".monitor-chart-footer")).toContainText("已降采样");
    expect(audit.errors).toEqual([]);
  });
}

test("Stage I seven-day aggregates drill from an actual event bar and respond at tablet widths", async ({ page }) => {
  const audit = await fixture(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto(`/monitor?device=${MONITOR_DEVICES[2]}&window=7d`);
  const chart = page.getByRole("img", { name: "运行趋势与事件频次" });
  await expect(chart.locator("canvas")).toBeVisible();
  expect(audit.calls.filter((call) => call.path.endsWith("/events") || call.path.endsWith("/series"))).toHaveLength(0);
  await chart.scrollIntoViewIfNeeded();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: "../docs/evidence/v3.2-realtime-monitor/images/realtime-monitor-week.png", fullPage: true });
  const box = (await chart.boundingBox())!;
  await chart.click({ position: { x: 60 + (box.width - 115) * 7 / 12 - 6, y: 480 } });
  await expect(page.getByRole("button", { name: "返回 7d 总览" })).toBeVisible();
  await expect(page.getByRole("img", { name: "实时双联波形" }).locator("canvas")).toBeVisible();
  expect(audit.calls.filter((call) => call.path.endsWith("/events")).every((call) => call.end - call.start < 86400_000)).toBe(true);
  await page.getByRole("button", { name: "返回 7d 总览" }).click();
  await expect(chart.locator("canvas")).toBeVisible();
  for (const width of [1050, 700]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  }
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox", { name: "搜索命令或会话" }).fill("实时监控");
  await expect(page.getByRole("option", { name: /实时监控/ })).toBeVisible();
  await page.keyboard.press("Escape");
  expect(audit.errors).toEqual([]);
});

test("V2 monitor wake phrase submits once with the selected device", async ({ page }) => {
  const audit = await fixture(page);
  const uploads = await mockVoice(page, "你好小图，检查电压");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/monitor?device=${MONITOR_DEVICES[2]}`);
  const created = page.waitForRequest((req) => req.url().endsWith("/sessions") && req.method() === "POST");
  const asked = page.waitForRequest((req) => req.url().endsWith("/runs"));
  await expect(page.locator(".voice-control button")).toHaveCount(1);
  await page.getByRole("button", { name: "语音待命" }).click();
  await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.evaluate(() => window.dispatchEvent(new Event("voice-test-tone")));
  expect((await created).postDataJSON()).toEqual({ default_source: MONITOR_DEVICES[2] });
  expect((await asked).postDataJSON()).toEqual({ prompt: "检查电压" });
  await expect(page).toHaveURL(/workspace\?session=monitor-session/);
  await expect(page.getByText("待命中 · 联网识别")).toBeVisible();
  await expect(page.locator(".voice-overlay")).toBeHidden();
  expect(uploads()).toBe(1);
  expect(audit.created()).toBe(1);
})

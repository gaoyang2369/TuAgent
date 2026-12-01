import { test, expect, type Page } from "@playwright/test";
import { diagnosis, message, tokens } from "../src/test/fixtures";
import type { Manual, SessionDetail } from "../src/api/types";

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
        "### 诊断结论\n检测到 **F30002** 过压事件。母线电压最高达到 **850 V**，已归档遥测证据及手册引用。\n\n| 信号 | 观测值 |\n| --- | --- |\n| 母线电压 | 850 V |\n| 电机温度 | 42 °C |\n\n建议核实制动电阻与减速时间配置。",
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
function pdfFixture() {
  const stream =
    "BT /F1 22 Tf 40 700 Td (SINAMICS G120 - Evidence fixture) Tj ET\n" +
    "% range test padding\n".repeat(11000);
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    `<< /Length ${Buffer.byteLength(stream)} >>\nstream\n${stream}endstream`,
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
  ];
  let text = "%PDF-1.4\n";
  const offsets = [0];
  objects.forEach((value, i) => {
    offsets.push(Buffer.byteLength(text));
    text += `${i + 1} 0 obj\n${value}\nendobj\n`;
  });
  const xref = Buffer.byteLength(text);
  text += `xref\n0 7\n0000000000 65535 f \n${offsets
    .slice(1)
    .map((n) => `${String(n).padStart(10, "0")} 00000 n \n`)
    .join("")}trailer\n<< /Size 7 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(text);
}
async function fixtures(page: Page, admin = false) {
  const errors: string[] = [],
    requests: { path: string; method: string; body: unknown }[] = [],
    ranges: string[] = [];
  const user = { ...tokens.user, role: admin ? "admin" : "engineer" };
  let current = structuredClone(session),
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
          { turn: 1, delta: "流式诊断已完成，母线电压需现场复核。" },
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
            description: "直流母线过压",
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
      const bytes = pdfFixture(),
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
    if (path === "/admin/users")
      return send(
        paged([
          user,
          {
            ...user,
            id: "other",
            username: "colleague",
            display_name: "其他工程师",
            role: "engineer",
          },
        ]),
      );
    if (path.startsWith("/admin/users/"))
      return send({ ...user, id: "other", ...req.postDataJSON() });
    return route.fulfill({ status: 204 });
  });
  return { errors, requests, ranges, pollCount: () => polls };
}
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
  await page.getByRole("button", { name: "注册工程师账号" }).click();
  await page.getByLabel("用户名", { exact: true }).fill("engineer");
  await page.getByLabel("邮箱", { exact: true }).fill("engineer@example.test");
  await page.getByLabel("密码", { exact: true }).fill("fixture-password");
  await page.getByLabel("确认密码", { exact: true }).fill("fixture-password");
  await page.getByRole("button", { name: "注册并进入工作台" }).click();
  await expect(
    page.getByRole("heading", { name: "诊断工作台", exact: true }),
  ).toBeVisible();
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
    page.getByRole("heading", { name: "诊断工作台", exact: true }),
  ).toBeVisible();
  expect(calls.at(-1)).toMatchObject({
    path: "/auth/login",
    body: { username: "engineer@example.test" },
  });
});
test("workspace: context, history, evidence, chart, PDF Range, trace, export and SSE", async ({
  page,
}) => {
  const state = await fixtures(page);
  await page.goto("/workspace?session=session-1");
  await expect(
    page.getByRole("heading", { name: "直流母线过压诊断" }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "管理后台" })).toHaveCount(0);
  await page.screenshot({
    path: ".smoke/workspace-desktop.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "6 小时", exact: true }).click();
  await expect
    .poll(() =>
      state.requests.some(
        (r) => r.method === "PATCH" && String(r.body).includes("21600"),
      ),
    )
    .toBe(true);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出", exact: true }).click();
  expect((await download).suggestedFilename()).toBe("record-1.md");
  await page.getByRole("tab", { name: "波形" }).click();
  await expect(
    page.getByRole("img", { name: "遥测时序波形与故障触发线" }),
  ).toBeVisible();
  await expect(page.getByText("80.0%")).toBeVisible();
  await page.getByRole("tab", { name: "链路" }).click();
  await expect(page.getByText("1,540", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "证据" }).click();
  await page.getByRole("button", { name: "[A5E03379753 · P317]" }).click();
  await expect(page.locator('canvas[aria-label^="PDF 第"]')).toHaveAttribute(
    "width",
    /[1-9]\d+/,
  );
  await expect
    .poll(() => state.ranges.some((r) => r !== "bytes=0-0"))
    .toBe(true);
  await page.getByRole("button", { name: "上一页", exact: true }).click();
  await expect(page.getByRole("spinbutton", { name: "PDF 页码" })).toHaveValue(
    "1",
  );
  await page
    .getByRole("textbox", { name: "诊断问题" })
    .fill("请继续分析母线电压");
  await page.getByRole("button", { name: "开始诊断" }).click();
  await expect(
    page.getByText("流式诊断已完成，母线电压需现场复核。", { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "继续生成" })).toBeVisible();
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
    page.getByRole("heading", { name: "直流母线过压诊断" }),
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
    await page.getByRole("button", { name: "注册工程师账号" }).click();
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
  const scope = dialog.getByRole("combobox", { name: "作用域", exact: true });
  await scope.click();
  await expect(dialog.getByRole("listbox")).toBeVisible();
  await dialog.getByRole("option", { name: "全局 · 所有工程师可见" }).click();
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
    await expect(page.getByRole("heading", { name: "直流母线过压诊断" })).toBeVisible();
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
  await page.getByRole("option", { name: "直流母线过压", exact: true }).click();
  await page.getByRole("combobox", { name: "诊断类型" }).click();
  await page.getByRole("option").last().click();
  await page.goto("/admin");
  await expect(page.getByRole("combobox", { name: "engineer 的角色", exact: true })).toBeDisabled();
  await page.getByRole("combobox", { name: "colleague 的角色", exact: true }).click();
  await page.getByRole("option", { name: "管理员", exact: true }).click();
  await expect.poll(() => state.requests.some((r) => r.path === "/admin/users/other" && String(r.body).includes('"role":"admin"'))).toBe(true);
  expect(state.errors).toEqual([]);
});

// Explicit live acceptance only: invoked by deploy/live_acceptance.py, never by test:e2e.
// No route interception, no fixture API responses, no saved credentials or browser traces.
import { chromium, expect } from '@playwright/test';
import { mkdir } from 'node:fs/promises';
import path from 'node:path';

let raw = '';
for await (const chunk of process.stdin) raw += chunk;
const config = JSON.parse(raw);
const emit = (event, data = {}) => console.log(JSON.stringify({ event, ...data }));
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1760, height: 1100 }, deviceScaleFactor: 1.5 });
const page = await context.newPage();
page.setDefaultTimeout(30000);
const errors = [];
const ranges = [];
page.on('pageerror', error => errors.push(error.message));
page.on('response', response => {
  if (response.url().endsWith('/file') && response.status() === 206) {
    ranges.push(response.request().headers()['range']);
  }
});
const base = 'http://127.0.0.1:4173';
let token, sessionId;
async function api(route, options = {}) {
  const response = await context.request.fetch(base + '/api/v1/' + route, {
    ...options, headers: { Authorization: `Bearer ${token}`, ...options.headers },
  });
  expect(response.ok(), `${options.method || 'GET'} ${route}: ${response.status()}`).toBeTruthy();
  return response.status() === 204 ? null : response.json();
}
try {
  const health = await context.request.get(base + '/api/v1/health');
  expect(health.status()).toBe(200);
  expect((await health.json()).checks.app_database).toBe('ok');
  await page.goto(base + '/login');
  await page.getByRole('button', { name: '注册游客账号' }).click();
  await page.getByLabel('用户名', { exact: true }).fill(config.username);
  await page.getByLabel('邮箱', { exact: true }).fill(config.email);
  await page.getByLabel('显示名称').fill('验收演示工程师');
  await page.getByLabel('密码', { exact: true }).fill(config.password);
  await page.getByLabel('确认密码').fill(config.password);
  await page.getByRole('button', { name: '注册并进入工作台' }).click();
  await expect(page).toHaveURL(/workspace/);
  token = await page.evaluate(() => JSON.parse(sessionStorage.getItem('tuagent-auth')).state.accessToken);
  const visitor = await api('users/me');
  expect(visitor.role).toBe('guest');
  emit('registered_and_logged_in', { user_id: visitor.id });
  await expect.poll(async () => (await api('users/me')).role).toBe('engineer');

  const source = 'sim_f30002_overvoltage';
  const events = await api(`telemetry/sources/${source}/events?last_seconds=3600`);
  expect(events.new_trigger_count).toBeGreaterThan(0);
  const end = events.latest_confirmed_trigger.trigger.timestamp_ms + 30001;
  const start = events.latest_confirmed_trigger.trigger.timestamp_ms - 120000;
  const session = await api('sessions', { method: 'POST', data: {
    title: 'G120 母线过压 · 真实链路验收', default_source: source,
    default_window_mode: 'range', default_start_ms: start, default_end_ms: end, manual_scope: 'private',
  } });
  sessionId = session.id;
  await page.goto(base + '/workspace?session=' + sessionId);
  await expect(page.getByLabel('诊断问题')).toBeVisible();
  const series = await api(`telemetry/sources/${source}/series?fields=dc_voltage,speed_actual,current_actual,motor_temp&start_ms=${start}&end_ms=${end}`);
  expect(series.points.length).toBeGreaterThan(0);
  expect(series.fault_markers.length).toBeGreaterThan(0);
  emit('telemetry_verified', { points: series.points.length, fault_markers: series.fault_markers.length, source });

  await page.goto(base + '/manuals');
  await page.getByRole('button', { name: '上传 PDF 手册', exact: true }).click();
  await page.getByLabel('选择 PDF 文件').setInputFiles(config.pdf);
  await page.getByLabel('文档编号', { exact: true }).fill('TUAGENT-ACCEPTANCE-TEST');
  await page.getByLabel('版次', { exact: true }).fill('2026-12-TEST');
  await page.getByLabel('设备系列', { exact: true }).fill('SINAMICS G120');
  await page.getByLabel('控制单元', { exact: true }).fill('CU240E-2');
  await page.getByLabel('固件版本', { exact: true }).fill('V4.7 SP10');
  await page.getByLabel('起始页（可选）').fill('1');
  await page.getByLabel('结束页（可选）').fill('1');
  await page.getByLabel('构建向量索引').uncheck();
  const uploadResponse = page.waitForResponse(r => r.url().endsWith('/manuals/upload') && r.request().method() === 'POST');
  await page.getByRole('button', { name: '上传并构建索引' }).click();
  const uploaded = await uploadResponse;
  expect(uploaded.status()).toBe(202);
  const manualId = (await uploaded.json()).manual_id;
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect.poll(async () => (await api('manuals/' + manualId)).status, { timeout: 120000, intervals: [1000, 2000] }).toBe('ready');
  await expect(page.getByRole('table').getByText('已就绪')).toBeVisible();
  const manual = await api('manuals/' + manualId);
  expect(manual.indexed_entries_count).toBe(1);
  await page.getByRole('button', { name: '预览 SINAMICS_acceptance_test.pdf', exact: true }).click();
  await expect(page.getByLabel('PDF 第 1 页')).toBeVisible();
  await expect.poll(() => page.getByLabel('PDF 第 1 页').evaluate(c => c.width)).toBeGreaterThan(600);
  await page.getByRole('dialog').getByRole('button', { name: '下一页', exact: true }).click();
  await expect(page.getByLabel('PDF 页码')).toHaveValue('2');
  expect(ranges.some(range => range && range !== 'bytes=0-15')).toBeTruthy();
  await page.getByRole('dialog').getByRole('button', { name: '上一页', exact: true }).click();
  await mkdir(config.assets, { recursive: true });
  await page.screenshot({ path: path.join(config.assets, 'live-manual-preview.png') });
  emit('manual_ready_pdf_range', { entries: manual.indexed_entries_count, bytes: manual.file_size_bytes, range_requests: ranges.length });

  await page.goto(base + '/workspace?session=' + sessionId);
  if (config.model) {
    const responsePromise = page.waitForResponse(r => r.url().endsWith(`/sessions/${sessionId}/runs`) && r.request().method() === 'POST');
    await page.getByLabel('诊断问题').fill('请诊断当前固定时间窗内最近一次 F30002 跳闸，先更新分析规划，查询实际遥测及私有手册，提交结构化诊断记录并归档，最终正文包含基于遥测数据的 chart 围栏交互图表。私有手册是明确标注的合成验收文档，报告须说明它仅用于链路验收，不代表厂家建议；区分观测事实、候选原因与待核实项。');
    await page.getByRole('button', { name: '开始诊断', exact: true }).click();
    const response = await responsePromise;
    expect(response.status()).toBe(200);
    expect(response.headers()['content-type']).toContain('text/event-stream');
    emit('live_diagnosis_started');
    await expect(page.getByRole('complementary', { name: '分析规划' })).toBeVisible();
    await expect(page.getByRole('button', { name: '开始诊断', exact: true })).toBeVisible({ timeout: 900000 });
    const body = await response.text();
    const counts = {};
    for (const match of body.matchAll(/^event: (\w+)/gm)) counts[match[1]] = (counts[match[1]] || 0) + 1;
    expect(counts.tool_end).toBeGreaterThan(0);
    expect(counts.plan_update).toBeGreaterThan(0);
    expect(counts.text_delta).toBeGreaterThan(0);
    expect(counts.diagnosis_record).toBeGreaterThan(0);
    expect(counts.run_end).toBe(1);
    const detail = await api('sessions/' + sessionId);
    expect(detail.diagnosis_records.length).toBeGreaterThan(0);
    expect(detail.messages.some(m => m.role === 'tool_result')).toBeTruthy();
    const traces = await api('traces?session_id=' + encodeURIComponent(sessionId));
    const trace = traces.items.find(t => t.session_id === sessionId);
    expect(trace.status).toBe('completed');
    const fullTrace = await api('runs/' + trace.run_id + '/trace');
    expect(fullTrace.spans_json).toBeTruthy();
    await expect(page.locator('.message.assistant .markdown').last()).not.toBeEmpty();
    await expect(page.locator('.report-chart .chart canvas').first()).toBeVisible();
    await page.getByRole('button', { name: /步分析 · 查看过程/ }).last().click();
    await expect(page.getByRole('list', { name: '规划步骤' })).toBeVisible();
    await page.getByRole('button', { name: '关闭分析规划' }).click();
    const archived = await api('diagnoses/' + detail.diagnosis_records[0].id);
    expect(archived.markdown_report).toBeTruthy();
    emit('live_diagnosis_archived', { sse: counts, messages: detail.messages.length, records: detail.diagnosis_records.length, total_tokens: trace.total_tokens });
  } else emit('model_skipped', { reason: 'LLM_API_KEY is not configured' });
  await page.locator('.chat-messages').evaluate(el => { el.scrollTop = el.scrollHeight; });
  await page.screenshot({ path: path.join(config.assets, 'live-workbench.png') });
  await api('manuals/' + manualId, { method: 'DELETE' });
  const deleted = await context.request.get(base + '/api/v1/manuals/' + manualId, { headers: { Authorization: `Bearer ${token}` } });
  expect(deleted.status()).toBe(404);
  expect((await api('manuals')).items).toHaveLength(0);
  expect(errors).toEqual([]);
  emit('browser_complete', { page_errors: errors.length, manual_deleted: true });
} finally {
  // Navigation/disconnect aborts any unfinished run; Python stops the backend before DB cleanup.
  await browser.close();
}

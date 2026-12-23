# Phase 4 前端诊断工作台验证记录

[Web 平台 Phase 0～5 · 任务进度](../../../progress/2026-11-30-001-web-platform.md) · `18e1ef9`

验证日期：2026-12-01（北京时间）。基线提交：`8d8b0d3`。

## 实施范围与契约核对

开始前读取 `AGENTS.md`、当前进度、实施计划、产品决策、系统架构和 API 契约，并核对后端 `schemas/`、`api/v1/`、服务序列化，以及 SDK 诊断记录、Trace 与遥测健康返回结构。初始工作区干净，无前端目录。

本次新增代码全部位于 `frontend/`。`backend/`、`src/tuagent/` 和根 Python 依赖未修改。未触碰遥测库写操作，未修改现有 `.env` 或上传文件。

关键对齐项：

- 登录字段是 `username`，可承载邮箱；注册返回用户，随后登录获取 TokenPair。刷新与登出均提交 `refresh_token`。
- 所有分页使用 `items/total/page/page_size`；错误保留 `error.code/message/request_id`。收到 `401 TOKEN_EXPIRED` 才单飞轮换，并重放原请求。
- 诊断详情读取 `record_json` 和 `markdown_report`，SSE `diagnosis_record` 的 `record` 为 SDK 结构，随后按 ID 加载归档详情。
- 历史工具卡按 `run_id + tool_call_id` 配对 `assistant.tool_calls_json` 与 `tool_result`。历史消息无毫秒耗时字段，不伪造耗时；Trace 提供单调时钟跨度。
- Trace 顶层使用 `input_tokens/output_tokens`；`spans_json.usage` 保留 SDK 的 `prompt_tokens/completion_tokens`。`/traces` 没有会话筛选参数，按可见分页读取后在前端筛选。
- 遥测元数据字段为 `field_name/description/canonical_unit`；曲线使用 `points` 和独立 `fault_markers`。健康摘要使用 `status_breakdown.*.duration_ratio` 和故障、告警 `new_trigger_count`。
- PDF.js 直接携带 Bearer 读取 `/manuals/{id}/file`，禁用自动预取并启用 Range；初始小 Range 探测进入统一刷新逻辑。精确匹配文档号和版次，缺失在线原件时显示元信息与提示。
- 导出文件名在跨域未暴露 `Content-Disposition` 时回退至契约规定的 `{record_id}.md`，因此不需要后端 CORS 改动。

## 自动验证结果

环境：Windows / PowerShell，Node.js `v24.11.0`，npm `11.6.1`。依赖版本锁定于 `frontend/package-lock.json`。

| 命令 | 结果 |
|---|---|
| `npm run typecheck` | 通过；严格检查应用、单测、E2E 及配置文件 |
| `npm run lint` | 通过；0 error、0 warning |
| `npm run test` | 8 个测试文件，23 项通过 |
| `npm run build` | 通过；Vite 2460 modules transformed |
| `npm run test:e2e` | Chromium，6 项通过，12.9 秒 |

单元/组件测试覆盖：

1. SSE 跨字符分片、跨 UTF-8 字节分片、CRLF/LF、多行 `data:`、完整事件序列、心跳忽略、错误事件、无效 JSON、错误 Content-Type、阻塞读取取消。
2. 两请求同时过期仅刷新一次，两个请求都用新 Token 重试；旧 401 晚到不二次轮换；刷新失败清理凭据；登出后的迟到刷新不恢复登录；非 401 错误与 204。
3. 结构化事件、遥测、英文原文、待核实项和 Markdown；点击引用准确回调 `(document_number, edition, pdf_page)`。
4. 非管理员导航隐藏、直达管理员路由拦截、未登录重定向；历史并发工具回执恢复及错误状态。
5. 跨分页精确匹配版次、基线原件缺失、跨分页获取历史会话 Trace。
6. 北京时间转换、归档窗口解析、无时间窗不隐式查询、反向/超七天窗口拒绝。
7. 故障码高亮不改写代码块，GFM 表格正常，原始 HTML 不执行。
8. 停止生成使用 SSE 给出的 run ID，等待结算后才显示续跑；续跑调用 continue；异常 EOF 提供恢复入口并解锁输入。

## 浏览器与真实 HTTP 联调

通过临时 FastAPI 进程加载现有业务库配置，前端使用构建后的 Vite preview。首次启动因本地 JWT Secret 为空失败；改为仅在验证进程环境注入随机 Secret 后启动成功，未持久化任何密钥。

真实请求链路：`http://127.0.0.1:4173/api/v1/health` → Vite proxy → `http://127.0.0.1:8000/api/v1/health` → 应用业务库，返回：

```json
{"status":"ok","checks":{"app_database":"ok"}}
```

HTTP 状态为 `200`；`/login` 返回的 HTML 引用 `/assets/` 下生产构建产物。

浏览器其余五个用例使用 Playwright API 拦截的契约测试数据，不会写入真实用户、会话、手册或报告：

| 用例 | 已验证行为 |
|---|---|
| 认证 | 工程师注册、登录、调用 logout、邮箱登录；核对实际提交字段 |
| 工作台 | 参数 PATCH、历史工具、结构化证据、ECharts、健康摘要、Trace、Markdown 下载、PDF Canvas、Bearer 和 206 Range、SSE 回复与续跑入口 |
| 知识库 | 完整 multipart 上传、2 秒轮询至 ready、任务历史 |
| 报告与管理员 | 报告详情与关联会话链接、统计趋势、其他用户 PATCH、禁止修改自身角色/启停 |
| 响应式 | 390×844 登录和工作台可操作，文档宽度不超过视口，无 pageerror |

系统 Edge 自动化启动后立即退出，改用 Playwright 配套 Chromium 完成全部测试。一次测试定位器同时匹配状态下拉选项与状态徽章，已将断言限定到表格并等待上传完成，复测全绿。

人工查看生成的桌面与移动端截图，核对三栏布局、信息层次、手册引用与管理员表格。归档截图均为测试数据：

- [桌面诊断工作台](phase-4-workspace.png)
- [移动端诊断工作台](phase-4-workspace-mobile.png)

## 结果与交接限制

Phase 4 前端实现与本地验证完成。后端和 SDK 未改动，本次不重复其测试套件。临时预览由 Playwright 生命周期关闭，临时 FastAPI 随后关闭；结束时检查 4173、8000 端口无监听。

构建有非阻塞的大包提示：ECharts 分包约 `591.04 kB`（gzip `200.27 kB`）；PDF.js 分包约 `414.71 kB`，worker 约 `1232.30 kB`。页面采用路由懒加载与库分包，后续可继续拆分图表依赖。

本次未执行真实模型诊断、真实大 PDF 上传建库或生产跨域/代理性能测试。Phase 5 录制真实业务演示前配置稳定 JWT、模型服务和手册索引，并补做这些验证。测试截图不代表真实工业观测。

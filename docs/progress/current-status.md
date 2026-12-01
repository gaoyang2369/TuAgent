# 项目进度与交接看板（Progress & Handoff）

> **最后更新**：2026-12-01
>
> **当前阶段**：Phase 4 前端诊断工作台已完成并通过本地验收，准备交接 Phase 5 容器化、安全复查与展示收尾。

---

## 1. 阶段总览

| Phase | 目标 | 状态 | 关键产出 | 验收证据 |
|---|---|---|---|---|
| **前置** | TuAgent 核心诊断 Agent 引擎与 CLI（v0.3.0） | ✅ 已完成 | `src/tuagent/`、`tests/`、`docs/architecture-and-usage.md` | 既有离线测试套件 |
| **Phase 0** | Monorepo 规范、`AGENTS.md`、架构蓝图、DDL、API 契约与计划 | ✅ 已完成 | `AGENTS.md`、`docs/intent/`、`docs/product/`、`docs/architecture/`、`docs/plans/` | `docs/evidence/phase-0-verification.md` |
| **Phase 1** | FastAPI 后端骨架、MySQL 业务库迁移、JWT 鉴权与多用户隔离 | ✅ 已完成 | `backend/`、首版迁移、鉴权与资源归属校验 | [Phase 1 验证记录](../evidence/phase-1-verification.md) |
| **Phase 2** | Agent SSE 流式桥接、`abort`/`continue`、会话与诊断归档 | ✅ 已完成 | 会话、SSE、中止与续跑、诊断与 Trace 归档 | [Phase 2 验证记录](../evidence/phase-2-verification.md) |
| **Phase 3** | PDF 手册网页上传异步建库 + 遥测直连 API | ✅ 已完成 | 遥测曲线与事件、PDF 异步建库及授权预览、跨索引取证 | [Phase 3 验证记录](../evidence/phase-3-verification.md) |
| **Phase 4** | React + TypeScript 三栏诊断工作台与管理页 | ✅ 已完成 | `frontend/` 全功能页面 + ECharts + PDF.js | [Phase 4 验证记录](../evidence/phase-4-verification.md) |
| **Phase 5** | Docker Compose 一键部署、安全复查与展示包装 | ⬜ 待开始 | `deploy/`、`docker-compose.yml`、演示材料 | 待归档 |

---

## 2. Phase 3 完成情况

- MySQL 业务库 `TuAgent` 已执行首版迁移，8 张业务表和版本 `0001 (head)` 均已回读核对。
- 遥测 API 接入只读 SDK。真实 `dcma` 的 60 秒窗口复测中，曲线耗时 94.5～105.0 毫秒，事件耗时 89.8～89.9 毫秒。
- 手册上传、权限检查、异步解析与可选向量构建、Range 预览及删除均已接入。Agent 的 `all` 检索可同时引用全局与本人私有手册，SDK 已验证联合回执。
- 后端 41 项、核心 SDK 125 项测试通过。覆盖并发上传、失败任务恢复、向量构建失败后的旧索引保留、非流式 SSE 回退和管理员概览。

## 3. Phase 4 完成情况

- 新增 `frontend/`，完成认证与角色路由、三栏工作台、PDF 知识库、诊断报告库、管理员用户管理和七日趋势。
- 实现 Bearer 单飞刷新、带鉴权的 SSE、历史工具恢复、停止/续跑、结构化证据、Markdown 导出、遥测多信号图表、PDF Range 和引用页码定位、Trace 瀑布图。
- `typecheck`、`lint`、`test`、`build` 全部通过：23 项单元/组件测试，6 项浏览器验收。已视觉检查 1600px 桌面和 390px 移动端。
- 真实 FastAPI `/api/v1/health` 经生产预览代理返回 `200`，应用业务库检查为 `ok`。业务页面使用隔离的契约测试数据，无新增真实用户/手册/报告，无真实模型调用；后端与核心 SDK 无改动。
- 本次启动发现本地 JWT 密钥为空，仅为临时验证进程注入随机密钥，没有改写 `.env`。正式运行前需配置稳定的 `JWT_SECRET_KEY`。
- 启动与测试说明见 [前端 README](../../frontend/README.md)。依赖、构建产物、测试临时截图和 trace 均已忽略。

## 4. Phase 5 交接

1. 在 `backend/` 使用 `uvicorn app.main:create_app --factory` 启动。Agent 注册表、手册任务和索引写锁均在进程内，当前部署使用单个 ASGI worker。
2. 编写 Dockerfile、Compose 与 Nginx；前端 `npm run build` 输出 `frontend/dist/`。生产优先同源 `/api`，关闭 SSE 代理缓冲，启用 SPA 路由回退。图表与健康摘要已对齐同一对 `start_ms`、`end_ms`。
3. 手册管理页提交 multipart，收到 202 后轮询 `latest_job`。PDF.js 携带 Bearer，使用 Range 按需读取。部署时配置 `PUBLIC_API_BASE_URL`；跨域部署需确保 CORS 允许实际前端 origin。引用按文档号与版次精确匹配，本地基线原件缺失时显示说明。
4. 正常停止后端会等待在途建库任务结束。如进程异常退出，重新提交该手册的 rebuild 会将遗留任务标记为失败并重新建库。缺少向量配置时仍可做规则检索；删除手册后如需恢复该域的向量，重建任一剩余手册即可。
5. 继续保留 `dcma` 只读与业务库独立的边界。前端从 API 获取遥测和已授权 PDF。
6. 展示前配置有效 JWT、模型与手册索引，补做真实账号登录、真实 PDF 上传建库与真实模型诊断闭环，再录制演示。当前前端验收不能替代生产网络、真实模型和真实大 PDF 的性能验证。
7. 非阻塞优化：ECharts 分包约 591 kB（gzip 200 kB）有 Vite 大包提示；Trace 列表按当前契约需前端逐页筛选会话，大规模历史时可另行扩展后端筛选接口。

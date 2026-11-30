# 项目进度与交接看板（Progress & Handoff）

> **最后更新**：2026-12-01
>
> **当前阶段**：Phase 3 已完成并通过验收。下一步为 Phase 4 前端诊断工作台。

---

## 1. 阶段总览

| Phase | 目标 | 状态 | 关键产出 | 验收证据 |
|---|---|---|---|---|
| **前置** | TuAgent 核心诊断 Agent 引擎与 CLI（v0.3.0） | ✅ 已完成 | `src/tuagent/`、`tests/`、`docs/architecture-and-usage.md` | 既有离线测试套件 |
| **Phase 0** | Monorepo 规范、`AGENTS.md`、架构蓝图、DDL、API 契约与计划 | ✅ 已完成 | `AGENTS.md`、`docs/intent/`、`docs/product/`、`docs/architecture/`、`docs/plans/` | `docs/evidence/phase-0-verification.md` |
| **Phase 1** | FastAPI 后端骨架、MySQL 业务库迁移、JWT 鉴权与多用户隔离 | ✅ 已完成 | `backend/`、首版迁移、鉴权与资源归属校验 | [Phase 1 验证记录](../evidence/phase-1-verification.md) |
| **Phase 2** | Agent SSE 流式桥接、`abort`/`continue`、会话与诊断归档 | ✅ 已完成 | 会话、SSE、中止与续跑、诊断与 Trace 归档 | [Phase 2 验证记录](../evidence/phase-2-verification.md) |
| **Phase 3** | PDF 手册网页上传异步建库 + 遥测直连 API | ✅ 已完成 | 遥测曲线与事件、PDF 异步建库及授权预览、跨索引取证 | [Phase 3 验证记录](../evidence/phase-3-verification.md) |
| **Phase 4** | React + TypeScript 三栏诊断工作台与管理页 | ⬜ 待开始 | `frontend/` 全功能页面 + ECharts + PDF.js | 待归档 |
| **Phase 5** | Docker Compose 一键部署、安全复查与展示包装 | ⬜ 待开始 | `deploy/`、`docker-compose.yml`、演示材料 | 待归档 |

---

## 2. Phase 3 完成情况

- MySQL 业务库 `TuAgent` 已执行首版迁移，8 张业务表和版本 `0001 (head)` 均已回读核对。
- 遥测 API 接入只读 SDK。真实 `dcma` 的 60 秒窗口复测中，曲线耗时 94.5～105.0 毫秒，事件耗时 89.8～89.9 毫秒。
- 手册上传、权限检查、异步解析与可选向量构建、Range 预览及删除均已接入。Agent 的 `all` 检索可同时引用全局与本人私有手册，SDK 已验证联合回执。
- 后端 41 项、核心 SDK 125 项测试通过。覆盖并发上传、失败任务恢复、向量构建失败后的旧索引保留、非流式 SSE 回退和管理员概览。

## 3. Phase 4 交接

1. 在 `backend/` 使用 `uvicorn app.main:create_app --factory` 启动。Agent 注册表、手册任务和索引写锁均在进程内，当前部署使用单个 ASGI worker。
2. 以 [API 契约](../architecture/api-contract.md) 为基线实现登录、会话和三栏诊断工作台。ECharts 直接使用曲线的 `points` 与独立的 `fault_markers`。显式的 `start_ms`、`end_ms` 可让曲线和事件对齐同一时间窗。
3. 手册管理页提交 multipart 表单，收到 202 后轮询 `latest_job`。PDF.js 请求引用的文件路径时携带 Bearer Token，使用 Range 按需读取。部署时配置 `PUBLIC_API_BASE_URL` 为浏览器可达的 API 地址。
4. 正常停止后端会等待在途建库任务结束。如进程异常退出，重新提交该手册的 rebuild 会将遗留任务标记为失败并重新建库。缺少向量配置时仍可做规则检索；删除手册后如需恢复该域的向量，重建任一剩余手册即可。
5. 继续保留 `dcma` 只读与业务库独立的边界。前端从 API 获取遥测和已授权 PDF。

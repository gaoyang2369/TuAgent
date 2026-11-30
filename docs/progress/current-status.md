# 项目进度与交接看板（Progress & Handoff）

> **最后更新**：2026-11-30  
> **当前阶段**：Phase 0（架构设计、文档体系与契约冻结）已完成，准备进入 **Phase 1（后端基础骨架 + JWT 鉴权 + 多用户隔离）**

---

## 1. 阶段总览

| Phase | 目标 | 状态 | 关键产出 | 验收证据 |
|---|---|---|---|---|
| **前置** | TuAgent 核心诊断 Agent 引擎与 CLI（v0.3.0） | ✅ 已完成 | `src/tuagent/`、`tests/`、`docs/architecture-and-usage.md` | 既有离线测试套件 |
| **Phase 0** | Monorepo 规范、`AGENTS.md`、架构蓝图、DDL、API 契约与计划 | ✅ 已完成 | `AGENTS.md`、`docs/intent/`、`docs/product/`、`docs/architecture/`、`docs/plans/` | `docs/evidence/phase-0-verification.md` |
| **Phase 1** | FastAPI 后端骨架、MySQL 业务库迁移、JWT 鉴权与多用户隔离 | ⬜ 待开始 | `backend/` 基础框架 + Auth/User API + 越权测试 | 待归档 |
| **Phase 2** | Agent SSE 流式桥接、`abort`/`continue`、会话与诊断归档 | ⬜ 待开始 | `runtime_service` + SSE API + `diagnosis_records` | 待归档 |
| **Phase 3** | PDF 手册网页上传异步建库 + 遥测直连 API | ⬜ 待开始 | `manual_service` + `telemetry_service` + Range PDF 预览 | 待归档 |
| **Phase 4** | React + TypeScript 三栏诊断工作台与管理页 | ⬜ 待开始 | `frontend/` 全功能页面 + ECharts + PDF.js | 待归档 |
| **Phase 5** | Docker Compose 一键部署、安全复查与展示包装 | ⬜ 待开始 | `deploy/`、`docker-compose.yml`、演示材料 | 待归档 |

---

## 2. 本次完成内容（Phase 0）
1. 确立 **Monorepo 同仓库**方案（`src/tuagent/` + `backend/` + `frontend/`），严守核心 SDK 零 Web 耦合红线。
2. 创建根目录 [AGENTS.md](../../AGENTS.md)，固化 AI 接手流程、六类 `docs/` 目录规范、验证要求以及**每次验证后提交 Git** 的规范。
3. 冻结 Phase 0 核心设计文档：
   - 理解与决策：`docs/intent/project-intent.md`、`docs/product/product-decisions.md`
   - 架构与契约：`docs/architecture/system-overview.md`、`docs/architecture/database-schema.md`（8 张 MySQL 核心表完整 DDL）、`docs/architecture/api-contract.md`（全套 REST + SSE 协议）
   - 实施路线：`docs/plans/web-platform-plan.md`

---

## 3. 下一步行动（Next Action for AI / Developer）

下一会话可直接启动 **Phase 1**：
1. 在 `backend/` 初始化 FastAPI + SQLAlchemy 2.0 Async + Alembic 工程骨架与 `.env.example`。
2. 严格按照 `docs/architecture/database-schema.md` 编写 8 张表的 ORM 模型与首版 Alembic 迁移脚本。
3. 实现 JWT Access/Refresh Token 鉴权、RBAC 角色控制、`/api/v1/auth/*` 与 `/api/v1/users/me`、`/api/v1/admin/users`。
4. 编写 `pytest` 测试套件（可用 SQLite aiosqlite 跑离线单测 + MySQL 验证迁移），验证通过后归档 `docs/evidence/phase-1-verification.md` 并提交 Git。

---

## 4. 已知约束与待留意事项
- **双库隔离**：业务表放在独立 MySQL 库 `tuagent_app`，不要在现有工业遥测库 `dcma` 中建表。
- **PDF 手册解析特性**：当前 `tuagent.manual.importer` 针对 SINAMICS 列表手册 4.2 节格式解析，网页上传表单需保留 `ManualEdition` 元数据与可选页码区间输入，并优雅展示 `ManualImportError`。
- **Windows 本地开发**：`manuals.sqlite3` 原子替换逻辑已考虑 Windows 文件句柄占用，Phase 3 实现 `manual_service` 并发建库时务必保留按 `index_dir` 粒度的异步锁。

# 项目进度与交接看板（Progress & Handoff）

> **最后更新**：2026-12-01
>
> **当前阶段**：Phase 1 已完成离线验收，下一阶段为 Phase 2（会话、SSE 与诊断归档）。

---

## 1. 阶段总览

| Phase | 目标 | 状态 | 关键产出 | 验收证据 |
|---|---|---|---|---|
| **前置** | TuAgent 核心诊断 Agent 引擎与 CLI（v0.3.0） | ✅ 已完成 | `src/tuagent/`、`tests/`、`docs/architecture-and-usage.md` | 既有离线测试套件 |
| **Phase 0** | Monorepo 规范、`AGENTS.md`、架构蓝图、DDL、API 契约与计划 | ✅ 已完成 | `AGENTS.md`、`docs/intent/`、`docs/product/`、`docs/architecture/`、`docs/plans/` | `docs/evidence/phase-0-verification.md` |
| **Phase 1** | FastAPI 后端骨架、MySQL 业务库迁移、JWT 鉴权与多用户隔离 | ✅ 已完成 | `backend/`、首版迁移、鉴权与资源归属校验 | [Phase 1 验证记录](../evidence/phase-1-verification.md) |
| **Phase 2** | Agent SSE 流式桥接、`abort`/`continue`、会话与诊断归档 | ⬜ 待开始 | `runtime_service` + SSE API + `diagnosis_records` | 待归档 |
| **Phase 3** | PDF 手册网页上传异步建库 + 遥测直连 API | ⬜ 待开始 | `manual_service` + `telemetry_service` + Range PDF 预览 | 待归档 |
| **Phase 4** | React + TypeScript 三栏诊断工作台与管理页 | ⬜ 待开始 | `frontend/` 全功能页面 + ECharts + PDF.js | 待归档 |
| **Phase 5** | Docker Compose 一键部署、安全复查与展示包装 | ⬜ 待开始 | `deploy/`、`docker-compose.yml`、演示材料 | 待归档 |

---

## 2. 本次完成内容（Phase 1）

- `backend/` 已提供 8 张业务表的 ORM 与 Alembic 迁移、业务库健康检查、注册登录、令牌轮换与吊销、个人统计、管理员接口及初始化 CLI。
- 业务连接使用 `APP_DATABASE_URL`。配置会拒绝把 `dcma` 或配置的遥测库名选作业务库。迁移与管理员 CLI 只读取数据库配置。
- 后端 20 个离线用例与 SDK 125 个用例通过。SQLite 完成升级、回滚、再次升级，MySQL 8 方言 SQL 已核对。2026-12-01 复测时已能选中 MySQL 8.0.46 的 `TuAgent` 业务库，后端健康检查返回 200。该账号可见表数为 0，实库 DDL 仍待验证。

---

## 3. Phase 2 交接

1. 从 `backend/app/services/ownership.py` 复用 `require_owner` 与 `user_scoped_query`。单条与列表查询都带上当前用户，消息经所属会话限定范围。
2. 实现会话 CRUD、归档与重置，先用往返测试固定 `messages` 和核心 SDK 的消息映射。
3. 按 API 契约实现 SSE 桥接、同会话并发锁、断连清理、abort 与 continue。使用 fake provider 覆盖事件顺序、中止、重入与跨用户访问。
4. 在一次事务内写入本次消息、Trace 和已核验的诊断记录，再验证归档查询与导出。

---

## 4. 已知约束与待留意事项
- **双库隔离**：业务表放在独立 MySQL 库 `tuagent_app`，不要在现有工业遥测库 `dcma` 中建表。
- **PDF 手册解析特性**：当前 `tuagent.manual.importer` 针对 SINAMICS 列表手册 4.2 节格式解析，网页上传表单需保留 `ManualEdition` 元数据与可选页码区间输入，并优雅展示 `ManualImportError`。
- **Windows 本地开发**：`manuals.sqlite3` 原子替换逻辑已考虑 Windows 文件句柄占用，Phase 3 实现 `manual_service` 并发建库时务必保留按 `index_dir` 粒度的异步锁。

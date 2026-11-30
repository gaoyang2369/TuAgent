# 项目进度与交接看板（Progress & Handoff）

> **最后更新**：2026-12-01
>
> **当前阶段**：Phase 2 代码、离线验收与真实模型联调已完成。下一阶段为 Phase 3（PDF 手册与只读遥测接口）。

---

## 1. 阶段总览

| Phase | 目标 | 状态 | 关键产出 | 验收证据 |
|---|---|---|---|---|
| **前置** | TuAgent 核心诊断 Agent 引擎与 CLI（v0.3.0） | ✅ 已完成 | `src/tuagent/`、`tests/`、`docs/architecture-and-usage.md` | 既有离线测试套件 |
| **Phase 0** | Monorepo 规范、`AGENTS.md`、架构蓝图、DDL、API 契约与计划 | ✅ 已完成 | `AGENTS.md`、`docs/intent/`、`docs/product/`、`docs/architecture/`、`docs/plans/` | `docs/evidence/phase-0-verification.md` |
| **Phase 1** | FastAPI 后端骨架、MySQL 业务库迁移、JWT 鉴权与多用户隔离 | ✅ 已完成 | `backend/`、首版迁移、鉴权与资源归属校验 | [Phase 1 验证记录](../evidence/phase-1-verification.md) |
| **Phase 2** | Agent SSE 流式桥接、`abort`/`continue`、会话与诊断归档 | ✅ 已完成 | 会话、SSE、中止与续跑、诊断与 Trace 归档 | [Phase 2 验证记录](../evidence/phase-2-verification.md) |
| **Phase 3** | PDF 手册网页上传异步建库 + 遥测直连 API | ⬜ 待开始 | `manual_service` + `telemetry_service` + Range PDF 预览 | 待归档 |
| **Phase 4** | React + TypeScript 三栏诊断工作台与管理页 | ⬜ 待开始 | `frontend/` 全功能页面 + ECharts + PDF.js | 待归档 |
| **Phase 5** | Docker Compose 一键部署、安全复查与展示包装 | ⬜ 待开始 | `deploy/`、`docker-compose.yml`、演示材料 | 待归档 |

---

## 2. Phase 2 完成情况

- 会话 CRUD、软归档、重置与 SDK 消息往返转换已接入所属用户校验。运行入口、归档查询与导出均使用同一套归属规则。
- SSE 运行支持心跳、中止和显式续跑。后台任务在独立事务中结算消息、统计、Trace 和已核验记录。断连、归档中止与结算失败回滚均有回归用例。
- 后端 31 个离线用例和核心 SDK 125 个用例通过。真实模型演练在临时业务库中写入 7 条消息、1 条 Trace、1 份诊断记录。
- 实库迁移按任务条件跳过：本地缺少 `backend/.env`。上次只读复测已确认可访问 `TuAgent`，本阶段尚未在远端核对 8 张业务表和版本 `0001`。

---

## 3. Phase 3 交接

1. 后端在仓库根目录安装 `python -m pip install -e ".[chat-completions,mysql,manual,manual-vector]" -e "./backend[dev]"`。启动入口为 `uvicorn app.main:create_app --factory`（在 `backend/` 运行）。当前运行注册表位于进程内，使用单个 ASGI worker。
2. 配置实库后，先核对 `backend/.env` 的业务库指向独立的空库 `TuAgent`，再执行 `alembic upgrade head`，核对表和版本并补记证据。
3. Phase 3 复用 AgentFactory 的只读遥测源及 Service 归属查询，实现遥测元数据、曲线与事件接口。沿用 SDK 的设备源白名单。
4. 实现全局与用户私有 PDF 上传、异步建库、授权预览和索引路由。`all` 范围需扩展为全局与当前用户索引联合检索；同一目录的建库任务串行执行。

---

## 4. 已知约束与待留意事项
- **双库隔离**：业务表放在独立 MySQL 库 `tuagent_app`，不要在现有工业遥测库 `dcma` 中建表。
- **PDF 手册解析特性**：当前 `tuagent.manual.importer` 针对 SINAMICS 列表手册 4.2 节格式解析，网页上传表单需保留 `ManualEdition` 元数据与可选页码区间输入，并优雅展示 `ManualImportError`。
- **Windows 本地开发**：`manuals.sqlite3` 原子替换逻辑已考虑 Windows 文件句柄占用，Phase 3 实现 `manual_service` 并发建库时务必保留按 `index_dir` 粒度的异步锁。

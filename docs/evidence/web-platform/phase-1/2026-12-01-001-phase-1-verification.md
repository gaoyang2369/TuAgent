# Phase 1 验证记录

[Web 平台 Phase 0～5 · 任务进度](../../../progress/2026-11-30-001-web-platform.md) · `6578eb1`、`78b8a5f`

2026-12-01，Windows / Python 3.13.13。后端使用独立虚拟环境安装 `python -m pip install -e "./backend[dev]"`。每个数据库测试使用单独的临时目录，测试退出时释放连接并清理文件。

| 从仓库根目录执行的命令 | 结果 |
|---|---|
| `pytest backend/tests -v`（后端虚拟环境） | 20 项通过 |
| `ruff check backend`（后端虚拟环境） | 通过 |
| `python -m unittest discover -s tests`（核心 SDK 环境） | 125 项通过 |
| `ruff check .`（核心 SDK 环境） | 通过 |

## 鉴权、隔离与接口

- 使用 HTTPX ASGITransport 通过实际 API 注册、登录和刷新。测试核对 Argon2 密码哈希、刷新令牌 SHA-256 摘要、两种登录标识、重复注册、错误密码、禁用账号及过期或被篡改的 Access Token。
- 两个并发请求消费同一个刷新令牌，一个成功，一个返回 401。数据库只保留一个有效后继令牌。过期、重放和登出后的刷新均返回 401。使用自己的 Access Token 吊销他人的刷新令牌返回 404。
- 管理员分页、关键词查询、角色与启停变更均通过。工程师访问管理接口以及管理员自禁用、自降权均返回 403。两次运行 `python -m app.cli seed-admin` 后只有一条管理员记录，密码哈希保持首次创建的值。
- 通过两名用户的会话、消息、Trace、诊断和手册数据验证归属查询。个人统计排除他人数据、归档会话及全局手册。读取他人会话或诊断与读取缺失记录均返回相同的 404 错误码。
- 业务库可用时健康检查返回 200，连接失败时返回 503。校验错误、认证错误、资源缺失、方法错误、CORS 预检拒绝及未预期异常均验证了错误码与请求追踪。错误体中的 `request_id` 与 `X-Request-Id` 一致。

## 迁移验证

1. 在临时 SQLite 库执行 `alembic upgrade head` 后，版本为 `0001`。逐表核对了 8 张业务表的列、索引名及外键级联，并读取 SQLite 索引元数据确认会话索引以 `updated_at DESC` 排序。
2. 执行 `alembic downgrade base` 后，8 张业务表全部移除，版本表为空。再次升级成功。单独运行 `alembic check` 返回 `No new upgrade operations detected.`。
3. 以 MySQL 方言执行 `alembic upgrade head --sql` 和 `alembic downgrade 0001:base --sql`。核对了建表与删表语句、无符号自增主键、枚举、MEDIUMTEXT、毫秒时间戳的自动更新、utf8mb4 排序规则、外键级联与降序索引。
4. 对提供的 MySQL 服务器进行了只读连接检查。账号能连接 MySQL 8.0.46，但选择 `TuAgent` 返回错误 1044，在账号可见的 schema 中也未找到 `TuAgent` 或 `tuagent_app`。本次实库检查止于权限确认，远端 DDL 尚待具备业务库权限的环境验证。
5. 2026-12-01 使用同一账号复测，`SELECT DATABASE(), 1` 返回 `('TuAgent', 1)`，该账号在业务库中可见 0 张表。将 FastAPI 应用连接到该库后，请求 `GET /api/v1/health` 返回 HTTP 200，`checks.app_database` 为 `ok`。本次复测仅执行只读查询。

## 后端入口

在 `backend/` 下从 `.env.example` 配置独立业务库的 `APP_DATABASE_URL` 和随机 `JWT_SECRET_KEY`。通过 `alembic upgrade head` 初始化业务表，使用 `uvicorn app.main:create_app --factory` 启动服务。健康检查路径为 `/api/v1/health`。

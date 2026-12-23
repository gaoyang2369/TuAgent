# Phase 3 验证记录

[Web 平台 Phase 0～5 · 任务进度](../../../progress/2026-11-30-001-web-platform.md) · `8d8b0d3`

2026-12-01，Windows，Python 3.13.13。离线端到端用例使用真实 FastAPI 路由、Bearer 鉴权、`httpx.ASGITransport` 和 Alembic 创建的临时 SQLite 业务库。PDF、索引与向量文件写入用例自己的临时目录。

| 在仓库根目录执行的命令 | 环境 | 结果 |
|---|---|---|
| `pytest backend/tests -v` | `backend/.venv` | 41 项通过，含 10 项 Phase 3 用例 |
| `ruff check backend` | 后端 Ruff 0.17.6 | 通过 |
| `python -m unittest discover -s tests` | SDK Python | 125 项通过 |
| `ruff check .` | SDK Ruff 0.15.21，与 Phase 2 相同的校验环境 | 通过 |
| `python -m pip check` | `backend/.venv` | 依赖一致 |

另用后端 Ruff 0.17.6 扫描整个仓库时，既有 `src/` 和根 `tests/` 分别报告 62 和 53 项。本阶段只修改后端与工程文档。

## MySQL 迁移

从现有 `backend/.env` 加载业务库配置，验证实际选库为 `TuAgent`，迁移前表清单为空。在 `backend/` 执行 `alembic upgrade head` 后，`alembic current` 返回 `0001 (head)`。独立连接回读 `alembic_version.version_num` 为 `0001`，表清单与 ORM 完全一致。8 张业务表为 `users`、`refresh_tokens`、`sessions`、`messages`、`run_traces`、`diagnosis_records`、`manuals`、`manual_jobs`，另有 1 张版本表。降级验证使用测试临时库。

## 遥测与延迟

离线源验证了四种设备源、元数据与单位、北京时间、缩放和偏移、保留尖峰的降采样、故障与报警触发点、健康摘要及错误映射。真实只读检查通过 ASGI 请求访问 `dcma.sim_normal`，使用临时 SQLite 完成注册与登录。最近 60 秒、两个信号、默认 `max_points=500`，以下为两轮观测。

| 接口 | 第一次 | 第二次 | 检查 |
|---|---:|---:|---|
| metadata | 123.9 ms | 61.8 ms | HTTP 200 |
| series | 105.0 ms | 94.5 ms | 两次均返回 20 点，HTTP 200 |
| events | 89.8 ms | 89.9 ms | 窗内 0 个故障事件，HTTP 200 |

省略时间窗参数后进一步实测默认 3600 秒窗口。两轮曲线请求分别耗时 186.9、137.2 毫秒，均返回 500 点；事件分别耗时 119.3、124.4 毫秒。四次均为 HTTP 200。同一快照的采样和前序点同时供绘图及 SDK 故障、报警扫描使用。以上为单用户实测，七天长窗和并发负载尚未测量。

业务库另外通过只读事务执行了管理员七日统计和带关键词的手册分页查询，确认两条 SQL 均适用于 MySQL。

## PDF、任务与运行时回执

- 合成单页 SINAMICS 格式 PDF 经真正的 `pypdf` 和 `import_manual` 解析出一条故障条目；完整下载与上传字节相同。`Range: bytes=0-15` 返回 206，正文逐字节等于原件前 16 字节，含 `Accept-Ranges: bytes` 与匹配总长的 `Content-Range`；越界请求返回 416。
- 路径遍历形式的文件名只用于显示，磁盘路径使用手册 UUID。错误魔数、超限、非法版次元数据和并发同域重复上传分别返回约定的 400、422 或 409。跨用户私有查阅、下载、重建和删除均返回 404，管理员同样受私有隔离限制。工程师修改全局手册返回 403。
- 真实索引与注入的确定性嵌入器验证了 80% 向量构建进度、同一索引上第二项任务排队及向量发布。注入解析或向量错误后，失败原因可查；向量失败前后已发布的索引与向量文件逐字节一致。未配置向量时任务成功并明确报告 `has_vectors=False`。在线 Ollama 服务不属于本次实测。
- 删除后，原件、已删内容的索引条目及过期向量均被清理，同域其他手册仍可命中。联合搜索覆盖全局与当前用户、跨域去重、不同版次提示与多码比较，另一用户的私有索引未出现在结果中。使用真实 Agent 工具回执提交的页码、原文与文档哈希通过 SDK 的 `submit_diagnosis_record` 核验。
- 非流式助手正文以一个 SSE `text_delta` 返回，已流式输出的轮次不会再次发送正文。管理员总览测试覆盖权限、资源计数、近七日窗口、零值补齐与平均耗时。

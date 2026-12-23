# ADR-003：后端采用 FastAPI + 双数据源读写隔离
- **决策**：
  - Web 后端采用 `FastAPI + SQLAlchemy 2.0 (Async) + Alembic`。
  - 明确区分两个数据库：
    1. **业务读写库（`tuagent_app`，MySQL）**：存放用户、会话、消息、诊断报告、Trace、手册任务。
    2. **工业遥测只读库（`dcma`，复用 `tuagent.telemetry`）**：只读连接，严禁建业务表。
- **理由**：
  - 符合企业生产环境“业务应用数据”与“工业生产/仿真采集数据”隔离的安全规范。
  - 与现有 `tuagent` 的 Python 3.11+ `asyncio` + Pydantic v2 技术栈零切换成本。

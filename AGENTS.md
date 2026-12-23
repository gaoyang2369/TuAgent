# AGENTS.md — TuAgent 开发协作与工程规范

本文件面向所有接手本仓库的 AI Agent 与人类开发者。**开始任何新任务前，请先通读本文件并阅读对应的进度文件。未知计划名时，从 [任务索引](docs/progress/README.md) 定位。**

---

## 1. 项目定位与 Monorepo 边界

TuAgent 是一个面向工业设备（SINAMICS G120 变频器）故障诊断的企业级全栈 AI 应用平台，采用 **Monorepo 单仓库分层解耦**架构：

```text
TuAgent/
├── src/tuagent/        # 核心 Agent 运行时 SDK（Pi Agent 循环、工具、Skills、Harness、CLI）
├── backend/            # FastAPI 应用后端（鉴权、多用户隔离、SSE 桥接、PDF 异步建库、诊断归档）
├── frontend/           # React + TypeScript + Vite 前端诊断工作台
├── deploy/             # Nginx 配置（SSE 无缓冲转发）、Dockerfile
├── docs/               # 结构化工程文档（见第 2 节）
└── tests/              # 核心 SDK 离线单元测试与回归脚本
```

### 强约束：单向依赖红线
1. **`src/tuagent/` 严禁反向依赖 `backend/` 或 `frontend/`**，且核心安装依赖保持精简（不得把 FastAPI/SQLAlchemy 等 Web 框架写入根 `pyproject.toml` 的基础 `dependencies`）。
2. **双数据源隔离**：
   - 工业遥测库（`dcma`，`tuagent.telemetry`）为**只读数据源**，禁止写入任何业务表。
   - 应用业务库（MySQL 独立库，如 `tuagent_app`）为**读写数据源**，存放用户、会话、消息、诊断归档、Trace 与手册元数据。
3. **多用户数据隔离（防 IDOR 越权）**：
   - `backend/` 所有涉及 `sessions`、`messages`、`diagnosis_records`、`run_traces` 和私有 `manuals` 的查询与写操作，**必须在 Service 层强制校验 `user_id == current_user.id`**（或明确校验管理员/全局共享权限）。
   - 禁止仅凭前端传入的 `session_id` / `manual_id` / `record_id` 直接读写记录。

---

## 2. `docs/` 文档目录规范（接手与进度追踪核心）

仓库使用统一的六类工程文档目录，所有阶段性设计、决策、计划、验证与进度必须归位存放：

| 目录 | 中文含义 | 用途与内容 | 维护时机 |
|---|---|---|---|
| `docs/intent/` | 理解文档 | 项目背景、业务目标、用户角色、系统边界、核心术语 | 项目启动或定位调整时更新 |
| `docs/product/` | 产品决策 | 产品形态、技术选型 ADR、交互决策、开源借鉴取舍 | 做出重要产品/技术决策时新增或更新 |
| `docs/architecture/` | 架构蓝图 | 系统架构图、数据库表结构 DDL、REST/SSE API 契约、部署拓扑 | 进入编码前冻结，契约变更时同步更新 |
| `docs/plans/` | 任务计划 | 每个计划的范围、依赖、阶段与验收标准 | 立项编写，范围变化时修订 |
| `docs/evidence/` | 验证证据 | 测试输出、越权检查记录、SSE 实测日志、性能与阶段验收报告 | 每轮验收独立留档 |
| `docs/progress/` | 进度与交接 | 每个计划一个同名文件，记录子任务、阻塞、交接与验收链接 | **每次阶段推进或会话结束前必须更新** |

> 既有核心引擎文档保留在原位以免破坏引用：`docs/architecture-and-usage.md`、`docs/agent-learning-guide.md`、`docs/diagnosis/`（供自动化回归测试使用，勿随意移动）。

### 文档命名与任务接手

- 正文统一用 `YYYY-MM-DD-NNN-英文短名.md`。同分类同日编号从 `001` 递增，证据跨子目录计号。`plans/` 与 `progress/` 一一同名。索引、既有核心手册、回归样本及附件例外。详见 [文档规则与示例](docs/README.md)。
- 每条 ADR、独立技术主题和验收批次分别建档。计划写范围与验收标准。**只在对应进度文件维护任务勾选、阻塞和下一步**，禁止向单一看板追加全部历史。

1. 读 `AGENTS.md`，确认工程红线与提交流程。
2. 已知计划名时直接读 `docs/progress/` 同名文件，否则从 [任务索引](docs/progress/README.md) 选取对应专项。独立新计划同步创建计划与进度文件并登记索引。
3. 从进度文件打开对应计划，只读相关阶段与所需的 [架构契约](docs/architecture/README.md)。按本次任务范围处理子任务，保留未验证或暂缓项。
4. 运行 `git status` 和 `git log -n 5 --oneline` 确认工作区状态。

---

## 3. 代码质量与验证要求

在宣称任何任务完成前，必须完成对应模块的本地验证：
- **核心 SDK (`src/tuagent/`)**：
  ```powershell
  python -m unittest discover -s tests -v
  ruff check .
  ```
- **后端 (`backend/`，Phase 1 起启用)**：
  - 运行 `pytest`（覆盖鉴权、多用户防越权、SSE 流式、手册上传等用例）与 `ruff check backend`。
  - 修改数据库模型必须通过 Alembic 生成可回滚迁移脚本，禁止手改线上表结构不留迁移记录。
- **前端 (`frontend/`，Phase 4 起启用)**：
  - 运行 `npm run typecheck`（`tsc --noEmit`）、`npm run lint` 与 `npm run build` 确保零类型错误和零构建错误。
- **验证证据留档**。验收后在 `docs/evidence/` 新建报告并登记 [验收索引](docs/evidence/README.md)。在对应进度文件勾选已验证任务、链接证据并记录未覆盖范围。整体状态变化时同步任务索引。纯文档修改检查命名、计划配对、本地链接和 `git diff --cached --check`。

---

## 4. Git 提交规范（必须执行）

**核心规则：每次修改并完成验证后，必须及时提交 Git，保持工作区干净、历史可追溯。**

1. **原子提交**：每次提交只包含一个清晰的功能、修复或文档阶段（例如一个子模块、一个 API 组或一个 Phase 验收），不要把大量不相关改动堆成一个巨型提交。
2. **先验后提**：提交前必须跑通该改动对应的测试、lint 或文档一致性检查，严禁提交无法运行或未验证的代码。
3. **提交信息格式**：使用清晰的中文或 `<type>: <中文简述>` 格式，例如：
   - `docs: 初始化 AGENTS.md 与 Phase 0 架构、表结构及 API 契约`
   - `feat(backend): 实现 JWT 登录鉴权与多用户隔离基础框架`
   - `feat(frontend): 完成诊断工作台 SSE 流式对话与工具调用卡片`
   - `fix(backend): 修复 SSE 客户端断开时未触发 agent.abort() 的问题`
4. **敏感文件严禁入库**：
   - 严禁提交 `.env`、`.env.local`、数据库密码、API Key、JWT Secret、用户上传的本地 PDF/索引文件（`storage/`）、本地数据库文件（`*.sqlite3` / `*.db`）及 `node_modules/`。
   - 仅提交 `.env.example` 作为配置模板。
5. **不主动 `git push` 或破坏历史**：除非用户明确要求推送远端，否则只执行本地 `git commit`；严禁使用 `git push --force` 或 `git reset --hard` 覆盖已有提交。

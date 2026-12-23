# TuAgent · 工业设备故障诊断 AI 平台

面向 SINAMICS G120 的企业级全栈诊断工作台：用只读遥测还原设备现象，用版本化手册追溯依据，用结构化证据与 Trace 保存诊断过程。

项目采用 Monorepo：独立 Python Agent SDK、FastAPI 业务后端和 React 工作台单向依赖。既可作为 Web 平台使用，也可通过 CLI 或 Python API 运行核心引擎。核心基础安装仅依赖 Pydantic，模型、MySQL、PDF 与向量能力通过 extras 按需安装。

![TuAgent 真实链路工作台](docs/assets/live-workbench.png)

截图为 Phase 5 历史界面。当前工作台采用规划面板与正文交互报告。截图来自真实 FastAPI、MySQL 模拟遥测和模型服务，使用临时演示账号及明确标注的合成验收手册；不代表厂家认证诊断或真实生产设备测试。账号与测试文件在验收后已清理。

## 平台能力

| 能力 | 实现与价值 |
|---|---|
| SDK / 平台解耦 | `src/tuagent/` 提供 Pi Agent 异步循环、10 个工具（含内存规划、只读取证与证据核验）、4 个渐进式 Skills 与 Harness；核心不反向依赖 Web |
| 双数据源隔离 | `dcma` 只读遥测与独立 MySQL 业务库分离；用户、会话、消息、诊断、Trace 与手册元数据落业务库 |
| 可取消的流式诊断 | Bearer 鉴权的 fetch SSE、自动显隐分析规划面板、会话互斥、abort/continue；结算并事务落库后发送终态 |
| JWT + RBAC | Access/Refresh 轮换、原子防重放、前端单飞刷新；Service 层归属校验与统一 404 防止 IDOR |
| PDF 异步知识库 | 私有/全局隔离、上传限额与去重、进度轮询、可选向量化、阶段发布与鉴权 Range 预览 |
| 正文交互报告与溯源 | Markdown 内嵌 ECharts 环图/柱图/单轴或双轴趋势图；引用按需打开 PDF，结构化归档提交前核验工具回执 |
| 工程可观测性 | 服务端保存每轮及并行工具 Trace、耗时和 Token；按用户与 session_id 过滤、分页及同范围汇总；报告检索与 Markdown 导出，管理员七日统计 |

## 全栈架构

```mermaid
flowchart TB
    Browser["React + TypeScript 工作台"] --> Proxy["Nginx 静态托管 / SPA / SSE 无缓冲"]
    Proxy --> API["FastAPI / JWT / RBAC / Service 归属校验"]
    API --> DB[("MySQL 业务库：读写")]
    API --> Runtime["SSE 桥接 / 活跃运行注册表 / 单 worker"]
    Runtime --> SDK["TuAgent SDK / Agent 循环 / Tools / Skills / Harness"]
    CLI["CLI / Python API"] --> SDK
    SDK --> LLM["模型服务"]
    API --> Telemetry["SDK 遥测查询"]
    SDK --> Telemetry
    Telemetry --> DCMA[("dcma 遥测库：只读")]
    API --> Jobs["PDF 异步解析与索引任务"]
    Jobs --> Storage[("持久卷：PDF / global 与 users 索引")]
    SDK --> Storage
```

```text
src/tuagent/   核心 SDK 与 CLI
backend/      FastAPI、业务 ORM、Alembic、权限与 SSE
frontend/     React 工作台、知识库、报告库、管理后台
deploy/       Nginx、启动入口、静态校验与真实验收脚本
docs/         理解、决策、架构、计划、证据与交接
tests/        核心 SDK 离线回归
```

## 技术栈

| 层次 | 技术 |
|---|---|
| Agent | Python 3.11+、asyncio、Pydantic v2、OpenAI-compatible provider |
| 后端 | FastAPI、SQLAlchemy 2 Async、aiomysql、Alembic、PyJWT、Argon2 |
| 前端 | React 19、TypeScript strict、Vite 7、Tailwind CSS 4、Zustand、React Router |
| 分析与知识 | ECharts 6、PDF.js 5、pypdf、SQLite 手册索引、可选 Ollama embeddings |
| 部署 | Python 3.12 / Node 22 构建镜像、Nginx、MySQL 8.0、Docker Compose |
| 验证 | unittest、pytest、Ruff、Vitest、Playwright Chromium |

## 快速开始 A：Docker Compose

需要 Docker Engine/Desktop 与 Compose，以及外部只读 `dcma` 数据源。Compose 自托管独立应用业务库，不生成工业模拟数据。

```powershell
Copy-Item .env.docker.example .env.docker
# 编辑 .env.docker：填写两组 MySQL 密码、对应业务 URL、JWT、遥测和模型配置
docker compose --env-file .env.docker up --build -d
docker compose --env-file .env.docker ps
Invoke-RestMethod http://localhost:8080/api/v1/health
```

打开 `http://localhost:8080` 注册游客账号。管理员可在管理后台将用户设为工程师并分配负责设备。启动入口自动等待业务库、执行 Alembic 迁移，再启动一个 Uvicorn worker。PDF 和索引保存在 `tuagent_storage` 命名卷；业务库保存在 `tuagent_mysql`。

连接已有 MySQL 时将 `COMPOSE_PROFILES` 设为空并修改 `APP_DATABASE_URL`。配置字段、管理员初始化、手动迁移、持久化与回滚见 [部署说明](docs/architecture/2026-12-01-001-deployment.md)。

上述命令使用本机 HTTP 入口。2026-12-09 已在 Linux 主机验证镜像构建、内网 HTTPS、健康检查和语音握手。代理 SSE、鉴权 PDF 分片与重启持久化的验证进度见 [部署交接](docs/progress/2026-12-08-006-linux-deployment.md)。

## 快速开始 B：本地开发

以下命令在仓库根目录开始执行（PowerShell）。先准备独立业务 MySQL 数据库，然后配置 `backend/.env`；业务 URL 不得指向 `dcma`，JWT 使用至少 32 字符随机密钥。

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -e ".[chat-completions,mysql,manual,manual-vector,dev]" -e "./backend[dev]"
Copy-Item backend/.env.example backend/.env
# 编辑 backend/.env，配置业务库、JWT、只读遥测与模型
Set-Location backend
.venv/Scripts/alembic.exe upgrade head
.venv/Scripts/uvicorn.exe app.main:create_app --factory --host 127.0.0.1 --port 8000
```

另开终端启动前端：

```powershell
Set-Location frontend
npm ci
npm run dev
```

访问 `http://localhost:5173`。Vite 将 `/api` 代理到后端，无需在前端放密钥。生产构建预览使用 `npm run build`、`npm run preview`。已有配置文件不要覆盖；跨域部署、构建参数与组件说明见 [前端 README](frontend/README.md)。

知识库中上传正式手册并填写适用范围、版次与页码；不配置 Ollama 也能使用规则检索。配置 `LLM_API_KEY` 后才能运行诊断。验收用合成 PDF 仅测试建库和证据链路，不作为真实设备操作依据。

## CLI 与 Python SDK 独立使用

### 1. 安装

```powershell
# 基础核心（仅依赖 pydantic）
pip install -e .

# 完整故障诊断与 CLI 环境
pip install -e ".[chat-completions,mysql,manual,manual-vector,dev]"
```

### 2. 环境配置（仓库根目录 `.env.local`，已被 Git 忽略）

```env
TUAGENT_API_KEY=your-api-key
HOST=127.0.0.1
MYSQL_USER=telemetry_reader
MYSQL_PW=your-mysql-password
DB_NAME=dcma
PORT=3306
```

### 3. 使用交互式 CLI（`tuagent-chat`）

```powershell
# 单次查询故障码与手册原因（无需连接 MySQL）
tuagent-chat --once "F30002 是什么意思？手册里列了哪些可能原因？"

# 多轮交互式诊断 + 会话持久化 + Trace 记录
tuagent-chat --source sim_f30002_overvoltage --last-seconds 3600 --session .local/chat.jsonl --trace .local/trace.jsonl
```

REPL 内置命令：`/history`（会话统计）、`/trace`（耗时/工具/Token 汇总）、`/reset`（重置会话）、`/exit`（退出），运行中按 `Ctrl+C` 可优雅中止当前回复而不退出 REPL。

### 4. Python API 调用

此示例从进程环境读取 `TUAGENT_API_KEY`；`.env.local` 作为遥测配置传入，不会替 Python 自动导出模型密钥。

```python
import asyncio
import os
from pathlib import Path
from openai import AsyncOpenAI
from tuagent import JsonlSessionStore, TraceRecorder
from tuagent.diagnosis import build_diagnosis_agent
from tuagent.providers import ChatCompletionsProvider

async def main() -> None:
    trace = TraceRecorder(Path(".local/trace.jsonl"))
    store = JsonlSessionStore(Path(".local/session.jsonl"))
    async with AsyncOpenAI(api_key=os.environ["TUAGENT_API_KEY"], base_url="https://api.deepseek.com") as client:
        provider = ChatCompletionsProvider("deepseek-flash", client=client, include_usage=True)
        agent = build_diagnosis_agent(
            provider,
            Path(".manual/index"),
            env_file=Path(".env.local"),
            history=store.load(),
        )
        result = await agent.run(
            "为 sim_f07011_overtemp 生成最近 6 小时的运行报告。",
            on_event=trace,
        )
        store.save(agent.history)
        print(result.text)
        print(result.usage, trace.summary())

asyncio.run(main())
```



## 验证

[诊断评测入口](tests/diagnosis_eval/README.md) 默认运行 dev 的 11 题。全量回放须指定 `--split all`，逐题 A/B 门禁另需 `--compare` 指定同版基线。

```powershell
python -m unittest discover -s tests
ruff check .
backend/.venv/Scripts/python.exe deploy/validate_config.py
backend/.venv/Scripts/python.exe -m pytest backend/tests -v
backend/.venv/Scripts/ruff.exe check backend
Set-Location frontend
npm run typecheck
npm run lint
npm run test
npm run build
npm run test:e2e -- --grep-invert "real FastAPI"
```

自 v3 起，工作台将工具过程放入规划面板，开始分析自动展开、结束后收起，支持手动查看历史过程；主对话保留最终回答及交互图表。终期修复与回归结果见 [v3.1 收尾验收](docs/evidence/v3.1-refinement/2026-12-01-018-product-v3-1-final-cleanup-verification.md)。此前真实模型、PDF 和归档链路的历史验证见 [Phase 5 终期验收](docs/evidence/web-platform/phase-5/2026-12-01-005-phase-5-final-acceptance.md)。

复现 v3.1 Lint 基线时，全仓 Ruff 使用 0.15.21，后端 Ruff 使用 0.17.6；较新 Ruff 对既有 SDK 的风格检查存在差异，具体环境见验收报告。

![鉴权 PDF 原文预览](docs/assets/live-manual-preview.png)

## 工程文档导航

| 入口 | 内容 |
|---|---|
| [AGENTS.md](AGENTS.md) | 协作规范、依赖红线、验证和本地提交规则 |
| [理解文档](docs/intent/2026-11-30-001-web-platform.md) | 业务背景、用户角色与边界 |
| [产品决策](docs/product/README.md) · [展示与简历素材](docs/product/2026-12-01-001-showcase-and-resume-brief.md) | 技术取舍、项目描述、面试问答和两分钟演示 |
| [架构蓝图](docs/architecture/2026-11-30-001-system-overview.md) · [DDL](docs/architecture/2026-11-30-002-database-schema.md) · [API/SSE](docs/architecture/2026-11-30-009-api-contract.md) · [部署](docs/architecture/2026-12-01-001-deployment.md) | 系统结构与运行契约 |
| [文档目录](docs/README.md) · [计划与任务](docs/progress/README.md) | 按专项查看子任务、交接和待复验事项 |
| [验证证据](docs/evidence/README.md) | 分阶段测试、真实联调、截图与环境限制 |
| [面试指南](docs/interview-guide/README.md) | 简历与实现讲解 |
| [核心架构与使用手册](docs/architecture-and-usage.md) | Agent 循环、工具、Skills、Harness 和建库命令 |
| [源码学习指南](docs/agent-learning-guide.md) | 从最小 Agent 到工具取消、证据核验的学习路径 |
| [F30002 报告](docs/diagnosis/F30002.md) · [结构化记录](docs/diagnosis/F30002.record.json) | 既有离线回归样本 |

当前平台按单实例设计。多副本、持久化分布式任务、大规模 Trace 查询及生产容量测试属于后续工作；静态配置和单次真实验收不替代生产可靠性验证。

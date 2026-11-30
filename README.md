# TuAgent

一个参考 **Pi Agent** 核心设计、使用 Python 3.11+（`asyncio` + Pydantic v2）实现的工业设备故障诊断 Agent 引擎与参考应用。

核心定位：**Pi Agent 异步运行时 + 9 个只读/核验工具 + 4 个渐进式 Skills + 五大核心业务能力 + 完备 Agent Harness**。基础安装仅依赖 `pydantic>=2,<3`，模型 SDK、MySQL 驱动、PDF 解析与向量检索均通过可选依赖按需引入。

---

## 核心全景

```mermaid
flowchart TB
    User["用户 / tuagent-chat CLI / Python API"] --> Agent["Agent 会话管理 (agent.py)"]
    Agent --> Loop["_RunLoop 状态机 (loop.py)"]
    Loop --> Transform["上下文转换 / 水位压缩 (context.py)"]
    Loop --> Provider["ModelProvider (ChatCompletionsProvider)"]
    Loop --> Exec["ToolExecutor (超时 / 并发 / 护栏)"]
    Loop --> Events["RunEvent 事件流"]
    Events --> Trace["TraceRecorder & Token Usage (trace.py)"]
    Agent -.持久化.-> Session["JsonlSessionStore (session.py)"]

    Exec --> T1["遥测工具 ×5 (telemetry/)"]
    Exec --> T2["手册与 RAG 工具 ×2 (manual/)"]
    Exec --> T3["Skill 按需加载 ×1 (skills/)"]
    Exec --> T4["结构化证据核验 ×1 (diagnosis/record.py)"]
```

### 一览表

| 维度 | 组成与能力 |
|---|---|
| **Pi Agent 架构** | 有状态会话 `Agent` + `_RunLoop` 多轮状态机、流式文本与工具调用分片组装、只读工具并发执行（按声明顺序写回）、严谨取消结算（`outcome_unknown` / `not_started`）与显式续跑 `continue_run()` |
| **9 个只读 / 核验工具** | 遥测 5 个（`get_signal_metadata`、`query_telemetry`、`summarize_telemetry`、`find_code_events`、`summarize_device_health`）+ 手册 2 个（`lookup_drive_code`、`search_manual`）+ Skill 加载 1 个（`load_skill`）+ 诊断证据核验提交 1 个（`submit_diagnosis_record`） |
| **4 个渐进式 Skills** | `telemetry-analysis`、`fault-diagnosis`、`diagnostic-report`、`operational-report`（`SKILL.md` 仅将 `name` + `description` 目录注入 `system_prompt`，命中任务时由模型调用 `load_skill` 按需加载全文） |
| **五大核心业务能力** | ① 原始遥测数据查询、② 窗口指标统计与事件计数、③ 故障码精确查询与手册检索、④ 带结构化证据核验闭环的故障诊断、⑤ 实时/周期设备运行报告生成 |
| **Agent Harness** | 结构化 `TraceRecorder`（JSONL 耗时/错误/调用统计）、`ModelUsage`（Token 汇总）、单工具超时 `tool_timeout`、单次运行预算（`max_run_seconds` / `max_tool_calls`）、按工具独立防死循环（`max_consecutive_tool_errors`）、上下文水位压缩（`compact_tool_results` + `trigger_chars`）、向量检索缓存与熔断器（`_Circuit`）、原子会话持久化（`JsonlSessionStore`） |

---

## 快速开始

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
HOST=10.108.12.164
MYSQL_USER=root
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

```python
import asyncio
from pathlib import Path
from openai import AsyncOpenAI
from tuagent import JsonlSessionStore, TraceRecorder, compose_event_handlers
from tuagent.diagnosis import build_diagnosis_agent
from tuagent.providers import ChatCompletionsProvider

async def main() -> None:
    trace = TraceRecorder(Path(".local/trace.jsonl"))
    store = JsonlSessionStore(Path(".local/session.jsonl"))
    async with AsyncOpenAI(api_key="...", base_url="https://api.deepseek.com") as client:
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

### 5. 离线测试与检查

```powershell
python -m unittest discover -s tests -v
ruff check .
python tests/check_overvoltage_report.py
```

---

## 文档导航

- **[系统架构与使用手册](docs/architecture-and-usage.md)**：完整查阅项目目录、Pi Agent 运行时、9 个工具契约、4 个 Skills、五大业务能力、Harness 机制、G120 模拟数据与手册建库命令。
- **[Agent 与 Harness 源码实战学习指南](docs/agent-learning-guide.md)**：面向学习者的 6 模块渐进课程——从最小 Agent 循环到并发取消、Skills、证据核验与 Harness 护栏，结合本项目真实代码行号、踩坑复盘与动手改造实验。
- **验收归档样本**：[F30002.md](docs/diagnosis/F30002.md) 与 [F30002.record.json](docs/diagnosis/F30002.record.json)（供 `tests/check_overvoltage_report.py` 与 `tests/test_diagnosis.py` 自动化回归使用）。

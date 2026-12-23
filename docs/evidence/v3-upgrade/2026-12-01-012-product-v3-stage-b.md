# v3 Stage B 后端验收记录

[v3 规划与图表 · 任务进度](../../progress/2026-12-01-002-product-v3-upgrade.md) · `5850a3a`

日期：2026-12-01。基线提交：`7eb5a35`。范围：`backend/`、后端测试及相关 API 契约、计划、进度和验收文档。

## 交付

- 新建不可变设备台账：四张现有模拟表按规范映射为 `DEV-01`～`DEV-04`、`1# 变频电机`～`4# 变频电机`、`SINAMICS G120`。设备接口返回六个约定字段，`description` 与显示名相同；保留 `table_name` 供兼容选源，不再通过显示文案提示故障。
- 只读 `metadata()` 使用 600 秒单调时钟 TTL 缓存，按数据源实例隔离并以表名/版本为键；同源并发请求合并读取，成功结果深拷贝返回，错误不缓存，过期后失败不返回陈旧值。源实例退役后弱引用缓存可释放。采样、事件、健康接口不缓存，仍从 SDK 只读源读取。
- Service 层显式创建 `default_window_mode="none"`、`default_last_seconds=NULL`、`manual_scope="all"` 会话，继续用 SQL NULL 覆盖旧 DDL 的 3600 默认值；历史会话、模型及迁移不变，既有 PATCH 时间窗转换与局部更新校验保留。
- AgentFactory 使用 Stage A 的可选参数注入别名、精确到秒的 `Asia/Shanghai` 当前时间、默认查询 1 小时/报告 24 小时、未明确设备主动询问及工具轮次纪律。删除旧 provider 提示包装，未选源但已配置的显式窗口仍传入上下文。`AGENT_MAX_RUN_SECONDS` 默认 180.0，拒绝非正数和非有限值。
- 后端新增 `tzdata>=2024.1` 依赖并在本地后端虚拟环境安装，解决 Windows 无系统时区数据库的问题；仅更新配置模板，不修改本地 `.env` 或根依赖。
- `update_plan` 成功完成时，从完整 JSON 回执提取规划并用 SDK `PlanArgs` 严格校验，紧随 `tool_end` 推送 `plan_update`，包含 `run_id`、递增 `sequence`、`turn`、`goal`、`steps`。SDK observer 不暴露 details，所用 content 与规划工具 details 等价；不解析截断摘要、不把调用参数当成成功回执。失败、缺失、非法回执不发送规划事件。
- Trace 的 `session_id` 条件在 `user_scoped_query(RunTrace, user)` 后应用，并供列表、分页总数与 Token 汇总共同使用。省略参数保持旧行为；他人或不存在的会话返回空列表和零汇总，管理员仍受私有记录隔离约束。

## 验证命令与结果

环境：Windows、Python 3.13.13、pytest 9.2.0；后端 Ruff 0.17.6，根目录 Ruff 0.15.21。

| 位置 | 命令 | 结果 |
|---|---|---|
| `backend/` | `.venv\Scripts\pytest -v` | 退出 0；`73 passed in 19.88s` |
| `backend/` | `.venv\Scripts\ruff check .` | 退出 0；`All checks passed!` |
| 根目录 | `ruff check .` | 退出 0；`All checks passed!` |
| 根目录 | `git diff --check` | 无空白错误 |

原有 44 项测试全部保留，通过后端旧鉴权、迁移、会话/归档、SSE、断连/中止、手册隔离与遥测回归；设备列表旧断言加强为完整六字段校验。新增 29 个测试用例（包含参数化实例）：

- Agent 工厂与配置 12 项：已选/未选设备 × 三种时间窗、北京时间与显示名注入、显式窗口保留、规划工具注册、实际超时生效、四种非法时长、环境覆盖。
- 规划事件 11 项：九种失败/非法/缺失/无关回执拒绝条件、下一轮模型尚未返回时规划已进入发送队列、API SSE 顺序/序号/重复调用 ID/完整规划及历史持久化。测试规划长度超过 240 字，验证未使用摘要截断内容。
- 会话与 Trace 2 项：新默认值真实落库、历史默认与 PATCH 兼容、`all` 的当前用户私有索引路径、跨用户 PATCH 拦截；Trace 多会话分页、总数与全结果 Token 汇总、普通用户与管理员隔离、直接调用 Service 仍受隔离、未登录与空参数校验。
- 缓存 4 项：600 秒边界、字段版本和源实例隔离、深层复制、失败重试、过期拒绝陈旧值、16 个线程任务只读库一次、命中缓存仍需鉴权。

首轮验证发现 Windows 环境缺少 `tzdata`，导致两项手册集成测试在 Agent 构建时失败；补齐后端运行依赖后完整重跑，73 项全部通过。

## 边界核验

- 本次未修改 `src/tuagent/`、根 `tests/`、`frontend/`、根 `pyproject.toml`、数据库模型或迁移脚本；无需新增迁移，不变更历史表默认值。
- 业务数据库测试使用临时 SQLite 与 Alembic；遥测/模型使用离线替身，没有向 `dcma` 写入任何数据，也没有调用真实模型或访问真实业务库。
- [API 契约](../../architecture/2026-11-30-009-api-contract.md) 已同步会话默认值、设备字段、元数据 TTL、规划 SSE 与 Trace 过滤/汇总语义。
- 前端消费、真实模型输出行为及真实 MySQL/浏览器端到端验收留待 Stage C～E；本阶段仅做原子本地提交，不推送。

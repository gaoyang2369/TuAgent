# 七天查询与工作台回归

[v3.2 监控与长窗查询 · 任务进度](../../progress/2026-12-01-004-realtime-monitor.md) · `f295253`、`a2971e7`、`b75cece`、`81ae1c7`、`76cd5f2`、`e4d01f7`

2026-12-07 在真实 dcma 上使用 SDK 的只读事务，固定同一结束时间，对 3# 变频电机并发执行默认信号的七天健康统计与故障事件查询。ToolExecutor 时限为 30 秒。下表为最终版本的一次并发抽测，持续负载下的延迟分布仍待采样。

| 工具 | 窗口采样点 | 回执状态 | 端到端耗时 |
|---|---:|---|---:|
| `summarize_device_health` | 201,599 | `ok` | 12.26 秒 |
| `find_code_events` | 201,599 | `ok` | 5.52 秒 |

MySQL 5.7.44 对同宽长窗按原始时间戳、行 ID 排序时，自选计划仍显示 `ALL / Using filesort`。使用已存在的 `uq_sim_timestamp` 后，采样 SQL 的 `EXPLAIN` 返回 `range / uq_sim_timestamp / Using index condition`。SDK 回归另行覆盖混合前导零、同一时间戳的多行、逆序、游标边界与缺少索引时的回退。

| 验证范围 | 命令 | 结果 |
|---|---|---|
| 核心 SDK | `python -m unittest discover -s tests -v`、`ruff check .` | 149 项通过，Ruff 通过 |
| 后端兼容回归 | 在 backend 中运行 `.venv\Scripts\pytest -v`、`.venv\Scripts\ruff check .` | 115 项通过，Ruff 通过 |
| 前端 | `npm run typecheck`、`npm run lint`、`npm test`、`npm run build` | 204 项通过，类型、静态检查与构建通过 |
| Chromium 模拟 API | `npm exec -- playwright test --grep-invert "real FastAPI"` | 25 项通过 |

浏览器断言覆盖草稿入口聚焦、推荐卡垂直居中、输入框增高到 160px 后回缩、窄屏展开规划时收起侧栏，以及 1280px 下四张监控卡标题与徽标的对齐。工具回执与会话操作的 Vitest 回归覆盖历史 3024 超时文案、首发创建失败后重试、重复提交、活跃故障与报警推荐、非当前会话管理和当前会话归档。Vite 仍提示现有图表分包超过 500 kB。

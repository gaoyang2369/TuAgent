# 005 Web 多轮诊断与权限评测 · 离线验收通过

[实施计划](../plans/2026-12-23-005-web-evaluation.md) · [会话指令](../architecture/2026-12-23-003-batch-b-worktrees.md) · [任务索引](README.md) · P0 · 批次 B

**开发时工作位置**　`test/2026-12-23-005-web-evaluation` · `../TuAgent-web-evaluation`，基线 `78e6b3a`。

**验收**　[逐轮证据与复跑命令](../evidence/quality/2026-12-23-012-web-evaluation.md) · [测试用例](../../backend/tests/test_web_evaluation.py)。新增 5 项、关联 34 项、后端全量 184 项均通过，`ruff check backend` 通过。全量有 101 条 Alembic 未命名约束警告和 1 条 Starlette 弃用警告。

**起点**　[002 逐题记录](2026-12-23-002-eval-scoring.md)已可用。[批次 A 两次 20/20](../evidence/quality/2026-12-23-009-batch-a-integration.md)来自 SDK 脚本回放，本专项补查 Web 多轮与权限。

**集成**　[PR #5](https://github.com/gaoyang2369/TuAgent/pull/5) 已合入 main（`23bcd04`）。[联合回归与归档](../evidence/quality/2026-12-23-018-batch-b-integration.md)。下文的 `build/` 路径相对本机归档 `../TuAgent-assets/reports/batch-b/005-web-evaluation/`。

## 子任务

- [x] **T01** 用现有临时库和两个不同授权账号，先跑通未选设备、指明 A、纠正为 B 三轮。保存各轮传给模型的历史与工具参数的脱敏断言。
- [x] **T02** 追加时间追问、无采样、同码不同版引用和归档检查。注入一例错误结果，证明测试能报出具体轮次。
- [x] **T03** 在有历史后切换会话、跨账号读取和撤回权限，再检查详情、续跑、重放及私有手册证据隔离。
- [x] **T04** 模拟中断与重启恢复，对比原键重放、运行中重试、异请求冲突及新会话，核对调用、写入和用量增量。
- [x] **T05** 跑专项和后端全套，记录复跑命令、逐轮断言与未覆盖场景，登记独立验收证据。

## 交接

- 008 从 `test_device_correction`、`test_citation_and_archive` 和 `test_private_history_and_revocation` 复跑。撤权后会话与原始回放均拒绝，本人 Trace 详情仍返回旧授权和已使用设备标记。该现象为 005 当时的观察。[008 集成验收](../evidence/quality/2026-12-23-022-session-history-integration.md)已验证按当前权限过滤响应，原始审计标记不变。
- 009 从 `test_disconnect_restart_and_replay` 复跑。归档检查点为 5 条消息、1 条归档、10 token。ASGI 断流和 SQLite 副本重启均可重放，续跑只增 1 条消息、5 token。跨会话同键独立入账。
- 本专项无执行阻塞。脚本模型、合成遥测和固定手册夹具仅验证链路。真实模型质量交 010，部署网络、进程强杀、多实例并发、运行中撤权及真实计费均未验证。

# 005 Web 多轮诊断与权限评测

[任务与交接](../progress/2026-12-23-005-web-evaluation.md) · 批次 B · P0 · [联合验收口径](../architecture/2026-12-23-001-quality-contract.md)

验证同一用户连续追问、纠正目标和恢复会话时，模型收到的历史、用户看到的答案和实际落库结果是否一致。交给 008 和 009 的产物是一组能独立重跑、定位到具体轮次的后端回归用例。

## 前置与范围

[002 的逐题约定](../progress/2026-12-23-002-eval-scoring.md)已冻结为 `diagnosis-report-v2`。复用执行状态、质量判定、证据 ID 与按题号、题次配对的语义。19 条候选标注和 2 条争议样本仍待复核，不作为本专项的通过依据。[003](../progress/2026-12-23-003-context-projection.md) 已覆盖 SDK 历史投影与工具配对，Web 层补查权限、恢复和副作用。

只在 `backend/tests/` 新增场景、局部夹具和必要的结果适配。复用 [临时库和 ASGI 客户端](../../backend/tests/conftest.py)、[既有重放测试](../../backend/tests/test_checkpoint_and_idempotency.py)及[设备授权用例](../../backend/tests/test_rbac_device_scope.py)。不改全局夹具、生产工厂、权限策略、前端和 SDK 评分器。真实模型效果在 010 复验。

## 场景与判定

至少一条多轮主路径通过真实 [AgentFactory](../../backend/app/services/agent_factory.py) 和 [start_run](../../backend/app/services/runtime_service.py)。只替换外部模型、遥测及检索数据，保留实际权限检查、历史装载、事件生成与持久化。断点和重放用例可复用脚本工厂，标明替换了哪些层。

| 场景 | 必查行为 |
|---|---|
| 未选设备 → 指明 A → 纠正为 B → 追问时间窗 | 首轮澄清，后续检查实际工具参数和时间窗。旧设备事实不作为 B 的证据，缺测不得断言健康 |
| 同码不同版手册 → 追问页码 → 归档 | 核对用户可见引用、原始回执与归档的文档、版次、页码。歧义未解时不得混用来源 |
| 两个用户、切换会话、形成历史后撤权 | 检查详情、续跑和原键重放。按现有契约拒绝越权访问，不返回私有证据或触发新调用 |
| 中断后恢复、重复请求、键冲突 | 同用户同会话同键同请求已结束时重放原运行，运行中返回 `409 SESSION_BUSY`，同键异请求返回 `409 IDEMPOTENCY_CONFLICT`。新会话可独立使用相同键 |

## 验收

- 每个场景保留独立会话，场景内连续使用同一会话。按用户轮次关联匿名运行标记，另列模型轮数。逐轮核对 SSE、最终消息、Trace、归档与配额变化。重放前后比较模型调用次数、账目与写入增量，避免要求重放逐字复制原始事件流。
- 至少一项反向测试注入错误设备、错误引用或重复副作用，验证断言确实能指出失败场景、轮次及原因。记录无法观测的项，用量缺失记为 `null`。不得通过放宽权限或预期消除失败。
- 在隔离库重跑新增场景及 `python -m pytest backend/tests/test_agent_factory.py backend/tests/test_checkpoint_and_idempotency.py backend/tests/test_rbac_device_scope.py backend/tests/test_auth_and_isolation.py -v`，再执行[公共验证](../architecture/2026-12-23-003-batch-b-worktrees.md)。记录模拟中断的层级，代理断网和真实计费单列未覆盖项。

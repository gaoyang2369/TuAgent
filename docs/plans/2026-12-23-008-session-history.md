# 008 长会话加载、分页与检查点评估

[子任务与交接](../progress/2026-12-23-008-session-history.md) · P1 · 批次 C 第一项 · [工作指南](../architecture/2026-12-23-004-batch-c-worktrees.md)

## 目标与基线

打开长会话只加载最近的完整对话，向上取更早记录，结算后仅同步变化。短会话、旧客户端、工具证据和续跑行为保持一致。按 [003 的输入契约](../progress/2026-12-23-003-context-projection.md)和 [005 的权限、重放场景](../evidence/quality/2026-12-23-012-web-evaluation.md)验收。

在 `3284042` 核对了三条路径。

- [会话详情](../../backend/app/services/session_service.py)按序加载全部消息及获准归档摘要。[工作台](../../frontend/src/pages/WorkspacePage.tsx)在初次打开、收到终帧、人工刷新时都取完整详情。侧栏会话列表已有分页。
- [运行服务](../../backend/app/services/runtime_service.py)从完整历史创建 Agent。已有检查点负责写入已提交消息，`persisted_count`、`message_count` 和 `total_history_len` 参与增量写入。浏览器分页不会自动降低模型请求前的恢复成本。
- [权限服务](../../backend/app/services/permission_service.py)复核全部保留历史。本人 [Trace 详情](../../backend/app/api/v1/traces.py)当前只校验归属，撤权后仍能看到历史设备标记。005 未发现私有引文泄露。

## 开发边界与验收

1. **先量测。** 固定脚本和合成数据，生成 10、100、1,000 轮，同一形态含多工具批次和大回执，另测中断尾部。分开测打开、向前翻页、结算与新 Run。记录读取行数、响应字节、首屏可交互时间、SQL 与鉴权耗时、对象恢复和投影耗时、峰值内存及首个模型请求前耗时。记录预热、重复次数和 P50/P95，样本不足时列原值。先保存原版结果、环境与目标，再在同一环境对照。
2. **先定接口。** 在[会话契约](../architecture/2026-11-30-004-api-sessions-runs.md)补充工作台读取方式和样例，保留无分页参数的旧详情。建议用会话内 `seq_no` 排他边界，旧页取更早、增量取更新、结果升序。明确页大小、下一游标、空页、无效游标、单轮超长和 reset 行为。不要拆开调用与成组回执。续跑可能换 run_id，旧数据可能无 run_id。只取当前展示需要的详情，保留可查看的原始授权依据。
3. **每次读取都鉴权。** 在 Service 层复用归属、活跃会话、设备、手册和全历史检查，覆盖页外旧轮、增量与按需详情。另一账号访问为 404，撤权本人按既有会话约定拒绝。用 005 重现撤权、降级后 `spans_json.access_scope` 的可见性。在[Trace 契约](../architecture/2026-11-30-008-api-traces.md)明确处理方式，优先仅隐藏不再获准的标记并保留可见统计，若详情含无法安全分离的内容则拒绝详情。测试有效授权、撤权、跨用户和旧记录。保持原始审计数据与原始回放的权限检查。
4. **工作台复用同一合并逻辑。** 初次打开、上翻、正常结算、手动刷新都使用同一套消息身份和顺序。旧页插入保持阅读位置，并发新增和重复请求不重不漏。reset 会清空消息并复用序号，重置或切换会话后丢弃旧响应。验证[时间线](../../frontend/src/lib/conversationView.ts)的工具配对、同 ID 跨批次、引用、归档、草稿、继续按钮及空会话。对照完整详情，翻完后消息与证据一致。固定页大小时长会话首屏和普通结算不再传全部历史，必须给出实际字节与时延变化。
5. **单独判断服务端成本。** 本轮默认保留全量授权恢复。仅在测出显著瓶颈时提出第二步，列收益、失效路径与回退。禁止以截断、模型投影或 Trace 替代原始历史。额外摘要库、缓存、迁移不作为分页验收前提。

主要改动限于会话 API、schema、服务、工作台历史和相关测试。权限复核可涉及 Trace 读取服务。保留 SDK、检索策略、运行写入和幂等协议。前端入口为 [sessions.ts](../../frontend/src/api/sessions.ts)、[types.ts](../../frontend/src/api/types.ts) 和工作台。009 接手发送与断流。分页可独立回退到旧详情，保留权限修复。

## 验证与交付

按工作指南跑全套，重点执行以下后端回归，并在 Vitest、Playwright 覆盖翻页与结算。另交付 009 可调用的刷新方式、过期响应处理、按运行定位的限制与测试样例。

```bash
python -m pytest -q backend/tests/test_{conversations,checkpoint_and_idempotency,history_tool,web_evaluation,rbac_device_scope,session_defaults_and_traces}.py
```

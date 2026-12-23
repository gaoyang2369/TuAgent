# v4.0 Harness · J～N 已验收，O 暂缓

[实施计划](../plans/2026-12-07-001-harness-engineering.md) · [返回索引](README.md) · 起始提交 `c317c55`

[技术规范](../architecture/2026-12-07-001-harness-engineering-spec.md) · [Trace 和运行指标](../architecture/2026-11-30-008-api-traces.md)

`90a005a` 确认按 J～N 收官。限流和指标为单 Worker 进程内状态，重启后指标重新累计。日配额用业务库检查点。扩容前需重新核对迁移版本，`0005` 已由设备权限使用。

## 待复验

- [ ] 用真实模型的输入用量校验 Stage L 窗口估算误差，注明模型、历史长度与费用。

## 暂缓的 Stage O

- [ ] O1 抽象会话锁和多 Worker 建库队列。
- [ ] O2 实现配置灰度与自动回退。
- [ ] O3 验证压测、备份恢复与单实例兼容性。

## 已完成

- [x] **J** 冻结 20 道任务，验证证据评分与费用统计。[验收](../evidence/v4.0-harness/2026-12-07-003-harness-stage-j-verification.md) `d9f0675`
- [x] **K** 验证逐轮检查点、崩溃恢复和幂等重放。[验收](../evidence/v4.0-harness/2026-12-07-004-harness-stage-k-verification.md) `746eca4`
- [x] **L** 校准窗口预算并隔离历史归档检索。[验收](../evidence/v4.0-harness/2026-12-07-005-harness-stage-l-verification.md) `c9fe462`
- [x] **M** 测试退避、背压、并发限制及日配额。[验收](../evidence/v4.0-harness/2026-12-07-006-harness-stage-m-verification.md) `9f44b5c`
- [x] **N** 接入请求追踪、脱敏回放和进程内指标。[验收](../evidence/v4.0-harness/2026-12-08-001-harness-stage-n-verification.md) `55cddb1`

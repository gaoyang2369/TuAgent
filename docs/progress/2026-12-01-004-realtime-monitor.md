# v3.2 监控与长窗查询 · 功能已验收，延迟长尾待复验

[实施计划](../plans/2026-12-01-004-realtime-monitor.md) · [返回索引](README.md) · 起始提交 `ac55ce0`

[遥测接口](../architecture/2026-11-30-005-api-telemetry.md) · [监控规范](../architecture/2026-12-01-005-realtime-monitor-spec.md)

热缓存 overview 最大 96.00 ms。四设备一小时事件查询共 40 次，其中 5 次超过 100 ms，最慢 5368.70 ms。七天并发抽测覆盖 201,599 点，仅代表该次只读查询。

## 待复验

- [ ] 重测四设备 1h `all_events`。保留逐次耗时、连接和事务启动耗时及数据库负载，复核是否每次均低于 100 ms。
- [ ] 持续采集时复测长窗查询与浏览器轮询的端到端延迟，区分数据库和 HTTP 请求耗时。

## 已完成

- [x] **H** 聚合四设备概览，单次扫描两类事件。[验收](../evidence/v3.2-realtime-monitor/2026-12-01-019-monitor-stage-h.md) `9a9e5ee`
- [x] **I** 联调双联波形、事件定位与工作台预填。[验收](../evidence/v3.2-realtime-monitor/2026-12-01-020-monitor-stage-i.md) `2a91b5c`
- [x] **P0/P1** 优化索引、轮询与下钻，记录真实库延迟。[验收](../evidence/v3.2-realtime-monitor/2026-12-01-021-monitor-dcma-benchmark.md) `5c2801f`
- [x] **七天回归** 抽测七天并发查询与工作台草稿首发。[验收](../evidence/v3.2-realtime-monitor/2026-12-07-001-seven-day-queries.md) `e4d01f7`
- [x] **分页** 修复侧栏改名、推荐与分页超时。[验收](../evidence/v3.2-realtime-monitor/2026-12-07-002-workspace-pagination.md) `dd3b197`

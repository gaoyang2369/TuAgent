# 008 长会话加载、分页与检查点评估 · 已合入 main

[实施计划](../plans/2026-12-23-008-session-history.md) · [会话指令](../architecture/2026-12-23-004-batch-c-worktrees.md) · [任务索引](README.md) · P1 · 批次 C

**前置**　003、005 已合入，见[批次 B 验收](../evidence/quality/2026-12-23-018-batch-b-integration.md)。规划合并提交 143be53 已核对。

## 子任务

- [x] **T01** 保存三档长短会话基线、冷暖条件、权限与中断快照。先跑 005 的纠正、引用归档、撤权和断流测试。
- [x] **T02** 补齐游标、完整轮、增量及重置契约。复现本人 Trace 撤权后的旧标记，明确字段可见性并补测试。
- [x] **T03** 实现授权分页、向前翻页和结算刷新，保留旧接口。对比短会话、连续工具调用、旧消息与跨页引用。
- [x] **T04** 验证并发新增、切换、重置、页外撤权、重启和续跑。复测读取与模型准备成本，记录是否需要额外恢复优化。
- [x] **T05** 完成全套检查，登记证据与索引，交付 009 可复用的工作台刷新入口和回归用例。

## 交接

- 同步基线 `143be5360cf54fa1a3149bca01faa0e75e5ff0c6`。SSH fetch 与本地 main、origin/main 一致。原开发分支 `perf/2026-12-23-008-session-history`，末次提交 `adf7e90`。独立复审通过，[PR #10](https://github.com/gaoyang2369/TuAgent/pull/10) 已合入 main（`6873002`），见[008 集成验收](../evidence/quality/2026-12-23-022-session-history-integration.md)。
- T01 [原版基线](../evidence/quality/2026-12-23-020-session-baseline.md)已保存。005 全部 5 项通过，4 档夹具与首屏运行通过。1000 轮首屏 18.1 MB，预定分页 10 用户轮。
- T02 [会话契约](../architecture/2026-11-30-004-api-sessions-runs.md)与 [Trace 契约](../architecture/2026-11-30-008-api-traces.md)已定。005 复现撤权和降级后仍含 B，改为按权限过滤响应，原审计和重放不变。14 项关联回归及后端 Ruff 通过，见 build/trace-{before,after}.log。
- T03 后端已实现。复用归属和全历史检查，补齐缺 Trace 的旧消息按旧授权规则拒绝。完整详情仍含归档。2 项分页用例及 22 项会话、权限、005 关联回归通过，见 build/page.log、build/initial-page.log。
- T03 [工作台](../../frontend/src/pages/WorkspacePage.tsx)已切换到 [refreshHistory 与 mergeHistory](../../frontend/src/lib/sessionHistory.ts)。前端类型、lint、构建和 run-controls 30 项通过。Chromium 159 验证上翻锚点偏差小于 2 px，草稿保留，旧页手册入口可打开，结算只追加一次。见 build/t03ui.log、build/e2e-paged.log。
- T04 专项 35 项、工作台 33 项、浏览器 2 项通过。覆盖旧页权限、重启增量与跨 Run、延迟上翻时切换和重置、未翻页直接继续后手工确认。见 build/focused.log、build/t04ui.log、build/t04e2e.log。build/paged/ 与原版同口径复测，1000 轮暖态打开 P50 10.57 ms，首个模型请求前 666.24 ms，其中投影 471.85 ms。本轮保持全量恢复与原检查点，不增加存储。
- T05 [性能对照、权限验收、复测路径与回退](../evidence/quality/2026-12-23-021-session-history.md)。SDK 248、后端 201、Vitest 274、Playwright 46 项通过，Ruff、类型、lint、构建通过。另测真实隔离服务 1000 轮未上翻即续跑，100 页与完整详情 5000 条逐项一致。首轮 E2E 重写的历史截图已恢复，复跑在 build/isolated/。未测生产、MySQL、真实模型和多实例。
- 代码提交依次为 ff18b9c、d0a7e04、bb26f32、a33e0b2、0906959。009 可复用 refreshHistory(current, "newer", signal) 和工作台 syncHistory，保留 reset 整页替换及组件过期检查。未加载、未提交或无运行号时不能用空增量判定运行结果。回退用无参数详情替换，保留鉴权修复。
- 以上 build 路径相对本机归档 `../TuAgent-assets/reports/batch-c/008-session-history/`。按集成验收中的清单校验，复测另用副本。[009 已完成集成](../evidence/quality/2026-12-24-001-run-retry-integration.md)。

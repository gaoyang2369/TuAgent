# 008 长会话分页 · 独立复审、主线验收与归档

[008 进度](../../progress/2026-12-23-008-session-history.md) · [开发基线](2026-12-23-020-session-baseline.md) · [开发验收](2026-12-23-021-session-history.md) · [009 交接](../../progress/2026-12-23-009-run-retry.md)

**通过**　[PR #10](https://github.com/gaoyang2369/TuAgent/pull/10) 从 `143be53` 合入六个提交。合并提交 `687300283ca94c63e9ec40a77478cbf01e1849a3` 与独立审查的 `adf7e90` 文件树一致。本地主线已快进同步。

## 独立复审与主线复验

- 合入前在独立副本通过 SDK 248 项、后端 201 项、Vitest 274 项、Playwright 46 项。另用不同页大小拼接 50 轮，206 条消息与完整详情逐字段一致。覆盖页外撤权、跨账号拒绝、Trace 标记过滤、角色降级和重置后序号复用。
- 合入后从主线导出隔离副本。后端会话、鉴权、检查点与重放等专项 35 项及上述独立用例 1 项通过。Vitest 274 项、Playwright 专项 2 项通过，覆盖上翻锚点、草稿与引用、结算去重、未上翻续跑及断流后手工刷新。根目录和后端 Ruff、前端类型检查、lint 和构建均通过。保留 Alembic 匿名约束及前端产物体积告警。
- 使用临时 SQLite、合成数据与模拟路由。未验证 MySQL、真实模型、多进程或生产网络。

## 独立性能对照

按开发验收的脚本对比 `ff18b9c` 和 `adf7e90`。以下来自独立复审的 `summary.txt`，取 1000 轮样本。

| 指标 | 全量读取 | 分页与增量 |
|---|---:|---:|
| 首屏消息条数 | 5,000 | 50 |
| 首屏响应字节 | 18,101,992 | 181,579 |
| 首屏接口暖态 P50 | 154.198 ms | 9.925 ms |
| Chromium 159 静态回放首屏暖态 P50 | 865.7 ms | 345.1 ms |
| 结算消息条数 | 5,002 | 2 |
| 结算响应字节 | 18,102,509 | 1,017 |

每组 5 次暖样本，部分计时与其他回归重叠。响应规模下降可复核，耗时仅供方向判断。模型准备仍读取 5,000 条。超长单轮、较大增量和持续上翻后的 DOM 占用仍有限制。

## 本机归档与复验

从仓库根目录进入 `../TuAgent-assets/reports/batch-c/`。总清单 `008-SHA256SUMS` 覆盖以下三个目录下的 200 个文件，含各自清单，已逐项验证。总清单 SHA256 为 `a3eee9ae3dd91383226f3b905cfdd438d9007cdfe6ff56aa8674293a31ef6a0f`。

| 目录 | 内容 |
|---|---|
| `008-session-history/` | 160 个源文件与开发工作树逐项比对。含原始 70 项清单、full 与 paged 数据、最终测试日志、截图、基准脚本及隔离复验辅助文件。另存来源清单与复验说明 |
| `review-008-kyXzj3y7/` | 26 项独立复审记录，含用例、计时、汇总脚本和全量回归日志 |
| `integration-008/` | 8 份主线复验日志和复跑说明 |

```bash
cd ../TuAgent-assets/reports/batch-c/ &&
sha256sum --quiet -c 008-SHA256SUMS &&
(cd 008-session-history && sha256sum --quiet -c SHA256SUMS SOURCES.sha256 build/SHA256SUMS) &&
(cd review-008-kyXzj3y7 && sha256sum --quiet -c SHA256SUMS) &&
(cd integration-008 && sha256sum --quiet -c SHA256SUMS)
```

复跑按各目录 README 在新副本中执行。早期失败日志和截图仅供排查。未保留可重建的依赖、浏览器下载缓存及临时健康检查库。

## 009 启动条件

005 断流与重放已验收，008 已进入主线。[工作台](../../../frontend/src/pages/WorkspacePage.tsx)的 `syncHistory` 负责上翻、结算和手工刷新。[历史合并](../../../frontend/src/lib/sessionHistory.ts)可复用 `refreshHistory(current, "newer", signal)`，保留串行读取、切换后丢弃旧响应、撤权处理和 `replaced=true` 时整页替换。空增量无法证明请求未执行。同键 POST 未命中时可能发起新运行，应先只读核对。009 已具备启动条件，本次未启动。

# 006 Embedding 接入与索引运行状态 · 已完成

[实施计划](../plans/2026-12-23-006-embedding-runtime.md) · [会话指令](../architecture/2026-12-23-003-batch-b-worktrees.md) · [任务索引](README.md) · P1 · 批次 B

**开发时工作位置**　`feat/2026-12-23-006-embedding-runtime` · `../TuAgent-embedding-runtime`，基线 `78e6b3a`。

**起点**　[003 接口](2026-12-23-003-context-projection.md)和 [004 实验条件](../evidence/quality/2026-12-23-008-retrieval-assets.md)已就绪。用户已提供 `OLLAMA_BASE_URL` 和 `EMBEDDING_MODEL=qwen3-embedding:8b`，仅在获准测试进程注入。已验证在线摘要与短句维度。

**集成**　[PR #7](https://github.com/gaoyang2369/TuAgent/pull/7) 已合入 main（`9c99a22`）。[联合回归与归档](../evidence/quality/2026-12-23-018-batch-b-integration.md)。下文的 `build/` 路径相对本机归档 `../TuAgent-assets/reports/batch-b/006-embedding-runtime/`。

## 子任务

- [x] **T01** 先给 `combined` 两份合成回执，一路向量成功、一路规则回退。交换顺序，记录当前行为和期望分路结果。列出三种作用域及默认基线选择条件。
- [x] **T02** 复用现有适配器，补齐未配置、无向量、断网、超时、模型摘要不符和过期索引测试。修正可复现的混合状态丢失。
- [x] **T03** 在独立存储验证构建、重载、切换中读取、失败恢复、删除与撤权，覆盖共享和两个用户的私有资料。
- [x] **T04** 校准知识库索引标签与当次查询记录，验证正常和降级路径。运行后端及相关前端检查。
- [x] **T05a** 核对在线模型、合成短句与获准材料范围。独立建库并重启测试实例，记录真实查询证据、冷启动、热查询与跨 Run 成本。
- [x] **T05b** 在冻结副本复跑 004 四组。交付逐组完成率、可比性、失效原因和脱敏报告，登记验收证据。

## 阶段验证

- T01 在基线交换两个成功命中的回执，向量在前时只报 rrf 且无回退，规则在前时只报 hybrid_concepts 和 embedding_timeout。修复后均为 mixed，保留两路实际模式与回退原因，命中仍按输入顺序交错。
- T02 的 `global` 在共享 SQLite 缺失且默认 SQLite 存在时才选 baseline。`private` 只查本人，`all` 合并共享或基线与本人索引。未配置走 hybrid_concepts，配置后请求 rrf，实际路径见 [手册契约](../architecture/2026-11-30-007-api-manuals.md)。
- 专项命令为 `python -m pytest backend/tests/test_manual_runtime.py backend/tests/test_manuals.py backend/tests/test_agent_factory.py -v` 和 `ruff check backend`。
- T03 专项 32 项通过，包含双私有库、共享与基线选择、发布中读取、失败回滚、删除期间的慢请求和已建工具撤权。首轮真实上传在 10 秒超时，批量构建对齐 SDK 的 90 秒后使用全新目录复验。
- T04 见[模拟与前后端验收](../evidence/quality/2026-12-23-014-embedding-runtime.md)。后端 187、SDK 242、前端 269、浏览器 44 项通过。知识库展示发布状态，当次查询由详情分路核验。
- T05a [真实建库与长批次复核](../evidence/quality/2026-12-23-015-embedding-build.md)已通过短范围建库、重启查询、原句和 PDF 验证。长批次缩小至 4 段后局部复验成功，专项 33、后端全量 188 通过。[全量重建与重启验证](../evidence/quality/2026-12-23-016-embedding-reload.md)覆盖 819–936 页，352 个条目、1,380 段，9/9 实际 rrf 无回退。

## 批次 B 独立复验整改

- [x] **P1** 在 `452b1e8` 复现查询期间删除和降为游客仍返回私有证据。修复后等待所有分路、分码和重试结束，按当前权限复核后再合并。两种情形的工具正文及详情均只保留共享引用。
- [x] **P2** 复现同库一本失效导致另一本命中被拒。现按来源和摘要保留有效命中并标记部分可用，保持版次歧义，比较缺码时不返回单边证据。
- `c792543` 的[独立整改验收](../evidence/quality/2026-12-23-017-embedding-review.md)覆盖专项 37 项、后端全量 192 项、Ruff 和 4 次真实混合查询。复用全量测试实例的独立副本，保留原建库及四组对照。真实私有分路撤权和删除后均为零命中，共享分路回退规则。未补查 SDK 返回范围之外的候选。

## 交接

- 010 参考[全量成本与引用](../evidence/quality/2026-12-23-016-embedding-reload.md)。Web 配置齐全请求 rrf，服务或矩阵异常可退回规则。单私有库冷查 1,548.37 ms，热查询中位 1,435.47 ms，跨 Run 中位 1,478.23 ms。批量建库每次最多 4 段，单次请求 90 秒，完整构建 43 分 25 秒。查询保持 10 秒。
- T05b 已完成[冻结四组对照](../evidence/quality/2026-12-23-013-embedding-benchmark.md)。逐题记录已归档至 `build/four.aWtI4i/{public-v2,dev,regression,section12}.json`，基线 `78e6b3a`，16 组可比且未降级。仅 fusion 满足 public-v2 历史门槛，其他划分有退步，保留当前策略。
- 完整实例保存在 `build/full.glffES/`，复验材料在 `build/review.zW9VRG/`。复跑使用新副本。未做生产部署、并发压力测试或真实生成模型评测。

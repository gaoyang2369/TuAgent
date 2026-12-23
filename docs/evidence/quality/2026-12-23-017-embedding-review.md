# 006 分路汇合后的权限复核与部分命中 · 2026-12-23

[专项进度](../../progress/2026-12-23-006-embedding-runtime.md) · [手册契约](../../architecture/2026-11-30-007-api-manuals.md) · [原建库与引用](2026-12-23-016-embedding-reload.md) · [冻结四组](2026-12-23-013-embedding-benchmark.md)

## 复现与判定

在 `452b1e8` 先读独立复验目录 `review-6DjsCZGW` 的 README、探针和原始结果。将探针复制到本 Worktree 的后端测试目录，复用临时 SQLite、独立存储和模拟 Embedding。原探针 3 项均失败，随后移出测试目录。正式回归按快慢分路的任务完成顺序控制等待点，不依赖旧权限函数。改动前同样 3 项失败，另 1 项多码完整性对照通过。

| 场景 | 修复前 | 修复后 |
|---|---|---|
| 私有分路完成，共享分路等待，删除私有手册 | 详情已 404，正文仍含私有证据 | 正文和详情只含共享命中，私有分路 access_revoked、0 条 |
| 同一等待点将用户降为游客 | 详情已 404，正文仍含私有证据 | 同上，两种场景均为 ok、partial=true |
| 私有库两本同码手册，第一本缺失 PDF 且重建失败 | 整路 access_revoked，删除第一本才恢复 | 仅保留第二本，分路 partial。删除第一本后恢复完整结果 |
| 版次和比较约束 | 用作完整性对照 | 查码保留 ambiguous_version、总数 2，仅显示 1 个有效候选。单库和跨库比较缺少任一代码时均无单边命中 |

所有分路、分码和必要重试结束后再打开新会话，检查账户、角色、私有归属和已发布条目。按来源和摘要筛选后才合并，避免相同摘要跨域授权。只对 SDK 已返回的候选过滤，不补查排名之外的段落。复核反映读取时的权限，后续取文件仍单独鉴权。未增加锁、权限缓存或跨请求事务。

## 后端验收

修复提交 `c792543`。在本 Worktree 的虚拟环境设置 `PYTHONPATH="$PWD/src:$PWD/tests"`，运行以下检查。

| 命令 | 结果 |
|---|---|
| `python -m pytest backend/tests/test_manual_runtime.py backend/tests/test_manuals.py backend/tests/test_agent_factory.py -v` | 37 通过，35.78 秒 |
| `python -m pytest backend/tests -v` | 192 通过，85.35 秒，109 条 Alembic 约束与 Starlette 测试客户端警告 |
| `ruff check backend`、`ruff check .` | 均通过 |

## 真实服务与规则回退

仅在测试进程注入服务配置。在线模型 qwen3-embedding:8b 摘要匹配冻结协议。tags 2.64 ms，合成短句 2,399.65 ms，1 × 4,096 全部有限，范数 1.00000034。复制原测试实例的应用 SQLite、PDF 和私有索引到两个独立目录。校验 352 条、1,380 × 4,096 矩阵、模型摘要及矩阵本体摘要。新建共享库只用合成 PDF，关闭其向量构建。所有查询均用 Web AgentFactory 的 `all` 作用域运行 dev 的 d203，limit 为 5。

| 测试实例与状态 | 工具耗时 ms | 共享分路状态与命中数 | 私有分路状态与命中数 | 汇总 |
|---|---:|---|---|---|
| A，初始两本共享手册 | 1,807.56 | ok，5 | ok，5 | ok |
| A，共享库一本丢失原件且重建失败 | 1,753.07 | partial，3 | ok，5 | ok，partial |
| A，前述状态下查询期间降为游客 | 1,827.72 | partial，3 | access_revoked，0 | ok，partial |
| B，一本共享手册，查询期间删除私有手册 | 1,973.75 | ok，3 | access_revoked，0 | ok，partial |

每行各运行一次，耗时用 perf_counter 计量，含等待点及相应操作。计数取权限过滤后、合并前的分路明细。四次私有分路均实际请求 embed 并执行 rrf，共 2 次 tags、4 次 embed。共享分路每次均因 vector_cache_missing 回退 hybrid_concepts。概要 mixed 表示执行路径，后两次最终只有规则证据。此表不用于推断检索质量或性能变化。

前两次可见正文第 2 条命中 F30022 的 cause，文档 A5E33839529、物理页 909、受控 URL、页锚点、文件与摘录摘要均和原建库记录匹配。后两次人为等待私有分路完成后再变更权限或删除。私有文件读取从 200、Range 206 变为 404，正文及详情均无私有文件摘要和 ID，共享文件仍返回 200。

本地记录位于 `build/review.zW9VRG/`，含 before.txt、formal-before.txt、targeted2.txt、full.txt 及两份测试副本的 review.txt，A 为 instance.XTUv8s，B 为 instance.wM68ny。原测试实例全文件摘要、冻结 PDF、SQLite 与矩阵摘要复核一致。未重建原库或重跑冻结四组，未调用生成模型，未改 SDK、前端、生产配置及其他专项。

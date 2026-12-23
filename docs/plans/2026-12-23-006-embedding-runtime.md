# 006 Embedding 接入与索引运行状态

[任务与交接](../progress/2026-12-23-006-embedding-runtime.md) · 批次 B · P1 · [联合验收口径](../architecture/2026-12-23-001-quality-contract.md)

在隔离环境跑通上传、向量建库、重载和查询。让维护者能从一次查询判断用了哪些索引、哪些分路降级，让用户了解当前手册可用的检索能力。

## 前置与现状

- [003 工厂约定](../progress/2026-12-23-003-context-projection.md)已交付。[Web 工厂](../../backend/app/services/agent_factory.py)调用 `build_diagnosis_agent` 后配置手册工具。沿用当前投影预算和权限守卫。
- [004 实测](../evidence/quality/2026-12-23-008-retrieval-assets.md)已核对 PDF、语料、模型摘要与 1,380 × 4,096 矩阵。上轮端点拒绝连接。本轮已提供 Ollama 地址和 `qwen3-embedding:8b` 配置，在线身份、维度和完整链路待验。
- [建库任务](../../backend/app/services/manual_jobs.py)已有向量构建分支。[运行路由](../../backend/app/services/manual_runtime.py)在地址和模型名均配置时请求 `rrf` 并允许规则回退。`combined` 合并命中时沿用首组字段，单路降级可能被遮蔽。[知识库页面](../../frontend/src/pages/ManualsPage.tsx)根据 `has_vectors` 显示启用状态，无法证明某次查询实际走了向量。

## 修改范围

负责 `backend/app/services/manual_{jobs,storage,runtime,service}.py`、必要的手册契约和知识库页面及对应测试。优先使用现有任务、索引元数据和工具回执。涉及公开字段变化时同步[手册 API](../architecture/2026-11-30-007-api-manuals.md)。沿用 SDK 的 [OllamaEmbedder](../../src/tuagent/manual/vectors.py) 和检索参数，保持未配置时的规则路径。排序和摘录归 007，不改 005 夹具。

## 验收

1. **来源与降级**　覆盖 `global`、`private`、`all`。按现行 `index_dirs` 规则，共享索引文件缺失时才选默认基线，私有索引按当前用户隔离。以一路向量成功、一路规则回退作为首个对照，再测无配置、无索引、超时、模型不符和过期矩阵。每路可追溯来源、请求与实际模式、回退原因及耗时。保留无结果、部分可用和失败的区别，不用请求模式推断实际命中。
2. **索引生命周期**　在临时存储完成新增、规则重建、向量重建失败、切换时读查询和删除。分别检查最近任务结果和当前有效索引。只有内容仍获授权且有效时才可沿用旧索引。两个用户均不得读到对方私有资料，删除或撤权后不可再检出相关内容。
3. **界面**　用现有字段准确表达索引是否含向量，查询实际路径由当次回执或 Trace 说明。对照未配置、已建向量及降级三种情形，避免静态标签承诺查询已使用向量。
4. **真实验证**　按[隔离与复跑步骤](../architecture/2026-12-23-003-batch-b-worktrees.md)先验模型身份。用获准 PDF 副本在独立测试实例上传建库，重启该实例后重读，核对至少一条无回退向量查询的文档、页码与可见原句。记录冷启动、热查询和跨 Run 的耗时、请求数与内存。另用冻结索引同批跑四组，分别报告可比性和质量。模拟通过、真实链路通过、冻结实验可比分开判定。

先运行 `python -m pytest backend/tests/test_manuals.py backend/tests/test_agent_factory.py -v` 和新增用例，再跑后端、受影响前端与交互检查。关闭测试实例向量配置后复验规则路径。没有真实成功证据时保留未验项，禁止以降级结果替代。

# TuAgent 文档

**接手开发从 [任务索引](progress/README.md) 开始。** 已知计划文件名时，直接在 `progress/` 打开同名文件。查历史测试用 [验收索引](evidence/README.md)。

| 需求 | 入口 |
|---|---|
| 诊断评测重构 | [策略与研究依据](product/2026-12-24-001-adr-017-diagnosis-evaluation.md) · [实施计划](plans/2026-12-24-001-diagnosis-evaluation.md) · [任务进度](progress/2026-12-24-001-diagnosis-evaluation.md) |
| 新会话接手 | [010 交接与下一步](progress/2026-12-23-010-quality-acceptance.md) · [A～C 成果与已知限制](evidence/quality/2026-12-24-002-quality-handoff.md) |
| 批次 C 集成 | [009 独立复审与集成归档](evidence/quality/2026-12-24-001-run-retry-integration.md) · [工作树与会话指令](architecture/2026-12-23-004-batch-c-worktrees.md) · [008 长会话](progress/2026-12-23-008-session-history.md) → [009 断流确认](progress/2026-12-23-009-run-retry.md) |
| 批次 B 集成 | [联合回归与归档](evidence/quality/2026-12-23-018-batch-b-integration.md) · [三个会话指令与 Worktree](architecture/2026-12-23-003-batch-b-worktrees.md) · [批次 A 联合回归](evidence/quality/2026-12-23-009-batch-a-integration.md) |
| 批次 A 并行开发 | [会话指令与 Worktree](architecture/2026-12-23-002-batch-a-worktrees.md) · [质量评审](intent/2026-12-23-001-quality-review.md) · [验收口径](architecture/2026-12-23-001-quality-contract.md) |
| 项目背景与首期范围 | [立项说明](intent/2026-11-30-001-web-platform.md) |
| 查询某项技术取舍 | [产品决策 ADR](product/README.md) |
| 开发与联调 | [架构目录](architecture/README.md) · [分模块 API](architecture/2026-11-30-009-api-contract.md) · [数据库](architecture/2026-11-30-002-database-schema.md) |
| 部署与迁移 | [Linux Docker 指南](architecture/2026-12-01-001-deployment.md) · [运行态复验](progress/2026-12-08-006-linux-deployment.md) |
| 核心引擎 | [使用手册](architecture-and-usage.md) · [学习指南](agent-learning-guide.md) · [诊断样本](diagnosis/F30002.md) |
| 项目展示 | [简历素材](product/2026-12-01-001-showcase-and-resume-brief.md) · [面试指南](interview-guide/README.md) |

## 命名

正文统一用 `YYYY-MM-DD-NNN-英文短名.md`，短名用小写字母、数字和连字符。日期为立项、首次成文或实际验收的日期。历史资料按原记录和 Git 首次提交回溯。修订沿用原名。

- 同一分类、同一天从 `001` 递增。`evidence/` 下所有子目录共用当日编号。ADR 在短名中保留决策编号。
- `plans/` 与 `progress/` 共用同一个文件名。即使跨日开工，也沿用立项日和计划编号。
- `README.md` 只做导航。保留根目录两篇核心手册、`diagnosis/` 回归样本、素材和截图原路径。

## 开始与交接

1. 在 `plans/` 写目标、范围、依赖和验收条件。为每项独立决策、接口主题或专项新建文档。已有契约修订回原文件。
2. 同步建立 `progress/` 同名文件，双向链接，在 [索引](progress/README.md) 增加一行。任务状态只在进度文件中勾选，索引仅在整体状态变化时调整。
3. 每次接手先看待办与阻塞，按需打开关联规范。验证通过后勾选任务并链接报告。未执行的验证保留空框并注明环境或依赖。
4. 每轮独立验收在 `evidence/` 对应专题下新建报告，记录命令、环境、结果和未覆盖范围，链接回任务并补充 [验收索引](evidence/README.md)。自动截图沿用测试脚本路径。

例如 [内网部署计划](plans/2026-12-08-006-linux-deployment.md) 与 [部署进度](progress/2026-12-08-006-linux-deployment.md) 同名。D3 对应 [HTTPS 验收](evidence/deployment/2026-12-09-002-https-voice.md)，D4 起记录客户端复验。

### 进度文件示例

以下片段展示新任务的写法，使用时将路径替换为同名计划与实际报告。

```markdown
# 专项名 · 进行中

实施计划链接 · 返回索引链接

## 待办与阻塞

- [ ] T2 在已登录浏览器中验证分片预览，记录 206 和越权拒绝。需要测试账号。

## 已完成

- [x] T1 核对预览接口的响应头。附验收报告链接。
```

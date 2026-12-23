# 批次 A 并行开发与 Codex 会话指令

[任务索引](../progress/README.md) · [质量评审](../intent/2026-12-23-001-quality-review.md) · [验收口径](2026-12-23-001-quality-contract.md)

在本机原仓库打开三个独立的本地会话，每个会话只粘贴下方一段。三个任务互不依赖，可以同时开始。每个会话负责创建一个本地分支和一个同级 Worktree，原目录保留在 `main`。采用此流程时，无需再让客户端预建 Worktree。

## 可以直接发送的指令

### 会话 002 · 诊断评分

```text
执行 TuAgent 批次 A 的 002。先读 AGENTS.md、docs/progress/2026-12-23-002-eval-scoring.md 和同名 Plan，再按 docs/architecture/2026-12-23-002-batch-a-worktrees.md 的公共步骤，从本机文档基线创建或核对并复用 002 的分支与 Worktree。只在该 Worktree 修改和提交。
从 J10、J12、J14 的五个误判反例开始，依次完成可执行的 T01～T05，覆盖逐题判定和回归退出状态。保留冻结基线，不动 SDK、提示词和手册评测。只做离线验证，标出需人工复核的样本。更新本专项 Progress 和验收记录，验证后本地提交。报告路径、分支、提交、测试、未覆盖项。不要推送、创建 PR 或合并。
```

### 会话 003 · 上下文压缩

```text
执行 TuAgent 批次 A 的 003。先读 AGENTS.md、docs/progress/2026-12-23-003-context-projection.md 和同名 Plan，再按 docs/architecture/2026-12-23-002-batch-a-worktrees.md 的公共步骤，从本机文档基线创建或核对并复用 003 的分支与 Worktree。只在该 Worktree 修改和提交。
先在 tests/test_token_budget.py 复现残缺 JSON、空回执和重复 Skill，再依次完成可执行的 T01～T05。保证原始历史、工具配对、纠正信息与归档可核验。只改 SDK 投影和相关测试，不改 Web、数据库或评测器。更新本专项 Progress 和验收记录，离线验证后本地提交。报告路径、分支、提交、测试、未覆盖项。不要推送、创建 PR 或合并。
```

### 会话 004 · 手册检索评测

```text
执行 TuAgent 批次 A 的 004。先读 AGENTS.md、docs/progress/2026-12-23-004-retrieval-benchmark.md 和同名 Plan，再按 docs/architecture/2026-12-23-002-batch-a-worktrees.md 的公共步骤，从本机文档基线创建或核对并复用 004 的分支与 Worktree。只在该 Worktree 修改和提交。
复用历史逐题复核脚本，把 22→14→7 做成可重复回归，推进 T01～T05。优先做离线统计、资产校验、故障注入、题集划分与文档校准。不要改 SDK 排序或冻结题集，不要访问默认内网地址。缺少获准的 PDF、索引或模型时继续其余任务，列出缺项，保留未验收状态。更新本专项 Progress 和验收记录，验证后本地提交。报告路径、分支、提交、测试、未覆盖项。不要推送、创建 PR 或合并。
```

## 公共步骤

### 1. 确定工作位置

在原仓库根目录只读检查。以本指南首次加入本地 `main` 的提交为统一起点。质量评审中的 `67bd91b` 是更早的代码快照，尚未包含本批计划。远端可能也没有这次文档提交。

```bash
git status --short --branch
git log -n 5 --oneline
git worktree list
git branch --list
base=$(git log -1 --diff-filter=A --format=%H main -- docs/architecture/2026-12-23-002-batch-a-worktrees.md)
test -n "$base" && git show -s --oneline "$base"
```

若没有找到基线，先定位含本指南和三个 Progress 的本地提交。确认目标分支、目录都未被使用且基线有效后，**只执行本会话对应的一行**。在同一终端使用上面的 `base` 值，分次执行时重新计算或使用其完整提交号。

| 会话 | 在原仓库根目录执行一次 |
|---|---|
| [002](../progress/2026-12-23-002-eval-scoring.md) | `git worktree add -b test/2026-12-23-002-eval-scoring ../TuAgent-eval-scoring "$base"` |
| [003](../progress/2026-12-23-003-context-projection.md) | `git worktree add -b fix/2026-12-23-003-context-projection ../TuAgent-context-projection "$base"` |
| [004](../progress/2026-12-23-004-retrieval-benchmark.md) | `git worktree add -b test/2026-12-23-004-retrieval-benchmark ../TuAgent-retrieval-benchmark "$base"` |

若中途恢复，先核对路径、分支、基线祖先关系和未提交内容。只有确认是本任务且无其他会话占用时才复用。分支已存在且没有检出时，可用 `git worktree add <目录> <已有分支>` 继续。遇到不明改动或路径冲突时保留现场，禁止强制切换、覆盖或删除。

### 2. 进入对应目录再编辑

后续每次命令执行都显式设置工作目录，编辑文件使用该 Worktree 内的路径。首次修改前和提交前分别用 `git rev-parse --show-toplevel`、`git branch --show-current` 和 `git status --short` 确认位置。若会话只能写原目录，请在新目录打开该会话继续，禁止回到原目录改代码。

每个 Worktree 使用自己的测试输出和依赖。Python 需 3.11 以上。已有依赖满足时可以直接运行。需要补依赖时在对应目录创建独立的 `.venv`，例如在 Bash 中执行以下命令。不要修改共享 Python 环境。

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev,chat-completions,manual,manual-vector,mysql]'
```

使用虚拟环境时先在本次终端执行 `source .venv/bin/activate`。每次打开新终端都要在目标 Worktree 重新设置源码路径。部分测试直接导入 `tests/` 下的辅助模块。

```bash
export PYTHONPATH="$PWD/src:$PWD/tests"
python -c 'from pathlib import Path; import tuagent; print(tuagent.__file__); assert Path(tuagent.__file__).resolve().is_relative_to(Path.cwd() / "src")'
```

不复制原来的 `.env*`、`storage/`、数据库、虚拟环境或可写索引。批次 A 可从离线测试开始，无需启动 Docker、连接生产数据或调用付费模型。004 的真实复跑使用另行提供的测试资产和显式服务配置。未经复核的候选题保留为草案。

### 3. 验证和交接

1. 先按同名计划验证专项，再执行 `python -m unittest discover -s tests -v` 和 `ruff check .`。测试失败时区分基线问题和本次引入的问题。记录执行环境、未执行项和原因。
2. 每个会话仅勾选本专项已验证的任务。按[文档规范](../README.md)新建独立证据，更新本专项索引条目。证据以实际验收日计号，分支间同日编号若冲突，在合入前顺延并修复链接。保留其他会话的索引内容。
3. 只暂存本任务的文件，核对 `git diff --cached --stat`、`git diff --cached --check` 和本地链接，验证通过后按任务做中文原子提交。保留 Worktree 供复核。报告基线、路径、分支、提交、已完成任务、验证结果、阻塞和下一步。

## 三个会话结束后

由一个会话汇总三份结果，检查代码边界、公共索引和证据编号。需要远端 PR 时，先确认公共文档基线已进入远端目标分支，再分别推送和发起 PR，以免三个 PR 重复包含同一批文档。任一分支合入后，其他分支在合入前重新核对集成版本并回归。未获授权时只保留本地提交。

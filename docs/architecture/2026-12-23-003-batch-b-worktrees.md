# 批次 B 并行开发与 Codex 会话指令

[任务索引](../progress/README.md) · [批次 A 联合回归](../evidence/quality/2026-12-23-009-batch-a-integration.md) · [验收口径](2026-12-23-001-quality-contract.md)

本指南核对的代码为 `15be3c6`。**待本指南和三个 Plan、Progress 合入本地 main 后再启动开发。** 在原仓库开三个独立本地 Session，分别复制一段。由各 Session 按下文建自己的 Worktree，客户端无需预建。三个专项可以并行，006 负责真实建库和四组基线复验，007 先做离线规则实验。

## 可直接复制的指令

### 005 · Web 多轮诊断与权限评测

```text
执行 TuAgent 批次 B 的 005。先读 AGENTS.md、docs/progress/2026-12-23-005-web-evaluation.md 和同名 Plan，按 docs/architecture/2026-12-23-003-batch-b-worktrees.md 核验公共基线，只创建或复用 005 的分支和 Worktree，只在其中修改和提交。
从同一会话未选设备、指明 A、纠正为 B 开始，依次完成可执行的 T01～T05。使用临时库、固定检索和脚本模型，保留 Web 工厂与服务层权限检查。覆盖撤权、归档、中断与幂等重放，检查逐轮证据和副作用。只增补 backend/tests 内局部测试，生产缺陷单独记录。复用现有测试工具，避免为边缘情况搭新框架。
按指南验证，更新本专项 Progress、验收报告和索引，验证后本地原子提交。报告目录、分支、提交、测试结果和未覆盖项。保留 Worktree，不推送、不建 PR、不合并。
```

### 006 · Embedding 接入与索引运行状态

```text
执行 TuAgent 批次 B 的 006。先读 AGENTS.md、docs/progress/2026-12-23-006-embedding-runtime.md 和同名 Plan，按 docs/architecture/2026-12-23-003-batch-b-worktrees.md 核验公共基线，只创建或复用 006 的分支和 Worktree，只在其中修改和提交。
先复现 combined 中一路向量成功、一路规则回退的情况，交换顺序检查分路状态。完成可执行的 T01～T05b。复用现有 Ollama 适配器和索引，负责后端多索引路由、建库及知识库展示，不改 SDK 排序、默认策略或现用配置。按指南隔离测试库和存储。只在具备授权配置和测试材料时做真实验证，先核对模型摘要及合成短句，再分开做独立建库与冻结四组对照。缺条件时继续模拟测试，记录缺项。不得输出地址、下载模型或覆盖冻结资产。
按指南验证，更新本专项 Progress、验收报告和索引，验证后本地原子提交。报告目录、分支、提交、模拟和真实结果及未覆盖项。保留 Worktree，不推送、不建 PR、不合并。
```

### 007 · 检索排序与可见摘录优化

```text
执行 TuAgent 批次 B 的 007。先读 AGENTS.md、docs/progress/2026-12-23-007-evidence-selection.md 和同名 Plan，按 docs/architecture/2026-12-23-003-batch-b-worktrees.md 核验公共基线，只创建或复用 007 的分支和 Worktree，只在其中修改和提交。
使用冻结只读索引复跑规则基线，从 b08、b19 定位损失，按 T01～T05 做单索引实验。只在 dev 调参，固定候选比较排序、固定顺序比较摘录，冻结后复跑公开回归。只处理 SDK 检索和相应测试，不修改 Web、冻结数据、评分器和默认策略。不读留出草案。缺有效向量组时继续规则实验。无稳定收益则保留旧行为、归档负结果。
按指南验证，更新本专项 Progress、验收报告和索引，验证后本地原子提交。报告目录、分支、提交、逐题变化、测试和未覆盖项。保留 Worktree，不推送、不建 PR、不合并。
```

## 共同起点与工作目录

在原仓库根目录检查以下信息。`base` 取本指南进入 `main` 的首个主线提交，确保三个会话使用相同基线。若集成负责人另行指定包含全部文档的更新提交，三个会话统一使用该提交。

```bash
git status --short --branch
git log -n 5 --oneline
git worktree list
git branch --list
base=$(git log --first-parent -1 --diff-filter=A --format=%H main -- docs/architecture/2026-12-23-003-batch-b-worktrees.md)
test -n "$base" && git show -s --oneline "$base"
```

若基线为空，先确认文档是否已合入。核对下表链接对应的三对文件在该提交中齐全。若本终端没有保留 `base`，重新执行上方查询。确认目标目录及分支尚未占用后，在同一终端只执行本人对应的一行。恢复会话时先核对已有 Worktree 的路径、分支和未提交内容，再在该目录运行 `git merge-base --is-ancestor "$base" HEAD` 确认包含公共基线。已有本任务分支且未检出时用 `git worktree add <目录> <分支>`。不强制覆盖已有目录或接管其他会话。

| 专项 | 创建命令 |
|---|---|
| [005](../progress/2026-12-23-005-web-evaluation.md) | `git worktree add -b test/2026-12-23-005-web-evaluation ../TuAgent-web-evaluation "$base"` |
| [006](../progress/2026-12-23-006-embedding-runtime.md) | `git worktree add -b feat/2026-12-23-006-embedding-runtime ../TuAgent-embedding-runtime "$base"` |
| [007](../progress/2026-12-23-007-evidence-selection.md) | `git worktree add -b perf/2026-12-23-007-evidence-selection ../TuAgent-evidence-selection "$base"` |

后续命令显式设置为对应 Worktree 的根目录。编辑和提交前检查 `git rev-parse --show-toplevel`、`git branch --show-current` 和 `git status -sb`。保留原仓库在 main。每个 Worktree 独立安装依赖，Python 3.11 以上。以下安装按需执行，重新打开终端时重新激活环境并设置源码路径。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,chat-completions,manual,manual-vector,mysql]'
export PYTHONPATH="$PWD/src:$PWD/tests"
python -c 'from pathlib import Path; import tuagent; assert Path(tuagent.__file__).resolve().is_relative_to(Path.cwd() / "src")'
```

005 和 006 分别在各自的虚拟环境中额外执行 `python -m pip install -e './backend[dev]'`。

## 数据与服务隔离

- **005、006**　复用 [conftest.py](../../backend/tests/conftest.py) 的 `db_url`、`app` 和 `client`。每个测试使用临时 SQLite、临时密钥、独立 storage 和 baseline。默认关闭 Ollama，005 全程固定响应。006 真实测试实例单独传入设置，重启时复用该实例自己的测试库和目录。不要把默认夹具改成联网。涉及数据库模型变化时按仓库要求提供可回滚迁移。
- **所有会话**　不复制主目录的 `.env*`、数据库、上传目录、虚拟环境或 `node_modules`。不接生产应用库，不操作现用 Compose、容器或共享卷。遥测用合成数据，工业库保持只读。各自使用 `build/` 下新目录，避免复用输出文件。需要真实端口时错开占用，Playwright 默认 4173。
- **006、007**　`../TuAgent-assets/manual-eval/` 下的 PDF 和 index 仅用于获准的只读对照，按 [004 资产摘要](../evidence/quality/2026-12-23-008-retrieval-assets.md)核对。006 写入实验用 PDF 副本和全新空索引目录，禁止原地重建、删除或覆盖。留出草案不参与本批实验。007 无需访问模型服务即可启动。

### 006 的真实服务核对

用户已提供内网 Ollama 配置。地址通过启动该 Session 的环境或获准终端单独注入 `OLLAMA_BASE_URL`，不要写入仓库、报告或日志。未继承时由操作者在实际运行命令的终端设置，可用 `read -rs -p 'Ollama URL: ' OLLAMA_BASE_URL` 后执行 `export OLLAMA_BASE_URL`。只需服务根地址，不附加 `/api`。不要改 `.env.docker`。下段仅在获准的 006 测试进程执行。

```bash
export EMBEDDING_MODEL=qwen3-embedding:8b
python - <<'PY'
import json
from pathlib import Path
import numpy as np
from tuagent.manual.vectors import OllamaEmbedder

protocol = json.loads(Path("tests/manual_eval/protocol_v2.json").read_text())
client = OllamaEmbedder.from_env()
if client.model != protocol["embedding_model"] or client.digest() != protocol["embedding_digest"]:
    raise SystemExit("在线模型与冻结协议不匹配")
x = np.asarray(client.embed(["测试手册条款检索"]), dtype=float)
if x.shape != (1, 4096) or not np.isfinite(x).all() or not np.linalg.norm(x):
    raise SystemExit("短句向量校验失败")
print("模型摘要及短句向量通过")
PY
```

短句成功后再验证真实链路。只向获准服务发送允许用于建库的测试材料。模型版本不匹配时停止冻结向量对比，保留原因，独立新版本实验另建基线。服务不可达时继续离线用例，不下载或切换模型。不要提交服务返回原文、私有 PDF、矩阵或逐题原始报告。

### 复跑示例

在对应 Worktree 根目录执行，先核对资产。007 用两组规则复跑。006 完成上述核对后另跑四组。同一服务上的性能对照分时进行，保持同一协议、顺序和预热方式。

```bash
assets="$PWD/../TuAgent-assets/manual-eval"
pdf="$assets/pdf/g120-cu240be-2-0223-en.pdf"
mkdir -p build
out=$(mktemp -d build/batch-b.XXXXXX)
```

007 复跑规则组。

```bash
python tests/manual_eval/evaluate_v2.py --split public-v2 --arms default rules_items \
  --pdf "$pdf" --index-dir "$assets/index" --out "$out/public-v2-rules.json"
```

006 通过短句验证后使用冻结只读副本，独立建库结果另存。

```bash
python tests/manual_eval/evaluate_v2.py --split public-v2 --arms default rules_items frozen_rrf fusion \
  --pdf "$pdf" --index-dir "$assets/index" --out "$out/public-v2-four.json"
```

按需将划分换为 `dev`、`regression` 或 `section12` 并更换输出名。退出码 0 表示完整执行，质量见逐组报告。退出码 1 表示有组不可比，2 表示参数或输出冲突。产品回退行为单独验证，正式向量组不能用规则结果填补。

## 验证与交接

1. 先跑各 Plan 专项。005、006 运行 `python -m pytest backend/tests -v` 与 `ruff check backend`。006 涉及前端时在 `frontend/` 执行 `npm ci`、`npm run typecheck`、`npm run lint`、`npm run test` 和 `npm run build`，交互变化再跑 `npm run test:e2e`。007 和任何涉及 SDK 的变动在根目录运行 `python -m unittest discover -s tests -v` 和 `ruff check .`。
2. 只更新本人 Progress 的勾选、阻塞和交接。按[文档规则](../README.md)在 `docs/evidence/quality/` 独立留档，按验收日期跨目录取号。并行会话先协调当天编号。仅更新本人在[任务索引](../progress/README.md)和[验收索引](../evidence/README.md)的条目，保留其他行。验证链接与 `git diff --cached --check` 后按阶段本地提交。
3. 向集成会话提交分支、路径、提交号、验证结果、已知限制及需归档的本地报告路径。合入前检查公共索引、证据重号和跨分支行为，重跑联合回归。先把需保留的报告复制到仓库外并校验，再考虑清理。开发会话不自行合并、推送或删除 Worktree。

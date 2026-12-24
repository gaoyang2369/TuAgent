# 批次 C 工作树与 Codex 会话指令

[任务索引](../progress/README.md) · [批次 B 验收](../evidence/quality/2026-12-23-018-batch-b-integration.md) · [验收口径](2026-12-23-001-quality-contract.md) · [立项检查](../evidence/docs/2026-12-23-019-batch-c-planning.md)

**按 008 → 集成复审 → 009 串行推进。** 两项共用工作台的历史、流式输出和结算刷新逻辑。009 的用例设计可以预读，开发基线要包含 008 已合入的代码与交接。按[原规划](../intent/2026-12-23-001-quality-review.md)，010 属于批次 D，待 008、009 集成后另行立项。

## 直接复制给 Codex

### Session 008 · 已合入，以下保留原始指令

```text
执行 TuAgent 批次 C 的 008 长会话加载与分页。先读 AGENTS.md、docs/progress/2026-12-23-008-session-history.md、同名 Plan 和 docs/architecture/2026-12-23-004-batch-c-worktrees.md。按指南从已同步且包含该文档的 main 创建或复用 perf/2026-12-23-008-session-history 和 ../TuAgent-session-history，只在该工作树工作。
依次执行 T01～T05。先保留 10、100、1000 轮基线和 005 的权限与续跑对照，再明确分页、结算和 Trace 可见性契约。覆盖打开、上翻、终帧后刷新、手动刷新、重置和撤权。保留旧详情和完整 Agent 历史，不为分页引入摘要库或新框架。把实际刷新接口、性能对照和回归用例交给 009，不接手幂等重试。
使用独立临时库、合成数据和离线测试，按指南验证。只更新有关契约、本专项 Progress、独立 Evidence 和索引，按阶段验证后本地提交。报告分支、提交、已测与未测、资产路径。保留 Worktree，不推送、不建 PR、不合并、不操作生产环境。
```

### Session 009 · 已合入，以下保留原始指令

[008 集成验收](../evidence/quality/2026-12-23-022-session-history-integration.md)与 [009 集成验收](../evidence/quality/2026-12-24-001-run-retry-integration.md)均已通过。下方工作树命令供复查开发流程。

```text
执行 TuAgent 批次 C 的 009 工作台断流确认与幂等重试。先读 AGENTS.md、docs/progress/2026-12-23-009-run-retry.md、同名 Plan 和 docs/architecture/2026-12-23-004-batch-c-worktrees.md。查阅 008 的 Progress 和验收，确认其集成提交已进入同步后的 main。若未合入，只报告依赖，不创建工作树。就绪后按指南创建或复用 fix/2026-12-23-009-run-retry 和 ../TuAgent-run-retry，只在该工作树工作。
依次执行 T01～T05。复用 008 刷新和合并逻辑，给 runs 与 continue 加入操作键。断流先只读确认，原请求确定且用户明确重试时才复用原键。区分新问、续跑、主动停止、两类 409、页面刷新和换账号。用 Vitest、Playwright 和 005 后端回归分别验证界面与实际副作用，避免重复渲染、提交、记账或归档。不要引入自动重试队列。
按指南隔离并验证。更新本专项 Progress、独立 Evidence 和索引，契约变化同步文档。按阶段验证后本地提交，报告提交、结果、缺测及需保留的资产。保留 Worktree，不推送、不建 PR、不合并、不操作生产环境。
```

## 工作树与基线

由各 Session 在原仓库根目录执行。下列检查针对首次创建。发现已有同名分支或目录，先核对 `git worktree list`、分支、基线和未提交内容，就地接手正确的工作树，避免重复创建或覆盖。若主线不一致，由集成会话先同步，开发会话不修改 main。

```bash
git status -sb
git log -5 --oneline
git worktree list
git fetch origin main &&
test "$(git rev-parse main)" = "$(git rev-parse FETCH_HEAD)" &&
git cat-file -e main:docs/architecture/2026-12-23-004-batch-c-worktrees.md
```

若 HTTPS 拉取失败且本机已配置该仓库的 GitHub SSH 访问，可用 `git fetch git@github.com:gaoyang2369/TuAgent.git main` 重试，再核对 FETCH_HEAD 与文档。检查均通过后，**仅选择当前专项**。记录 `git rev-parse HEAD` 的完整基线。规划时的 `3284042` 尚不含这批文档，不能直接用作开发起点。

**008**

```bash
git worktree add -b perf/2026-12-23-008-session-history ../TuAgent-session-history main &&
cd ../TuAgent-session-history
```

**009**　使用 PR #10 的主线合入提交，以下检查成功后才创建。

```bash
git merge-base --is-ancestor 687300283ca94c63e9ec40a77478cbf01e1849a3 main &&
git worktree add -b fix/2026-12-23-009-run-retry ../TuAgent-run-retry main &&
cd ../TuAgent-run-retry
```

## 开发环境

使用 Bash，在当前专项目录执行。Python 3.12 与 Node 22 可沿用批次 B 的版本。可执行文件与依赖各自安装，禁止复制主仓库的 .env、存储、数据库、虚拟环境和 node_modules。两项均不需要真实模型、Ollama、生产凭证或冻结手册。禁止操作现有 Compose、工业遥测库及业务库。使用合成遥测与临时手册。

```bash
git status -sb
git rev-parse HEAD
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,chat-completions,manual,manual-vector,mysql]' -e './backend[dev]'
export PYTHONPATH="$PWD/src:$PWD/tests:$PWD/backend"
unset APP_DATABASE_URL JWT_SECRET_KEY STORAGE_DIR DEFAULT_MANUAL_INDEX_DIR OLLAMA_BASE_URL EMBEDDING_MODEL VOICE_ENABLED VITE_API_BASE_URL
python -c 'from pathlib import Path; import app,tuagent; assert all(Path(mod.__file__).resolve().is_relative_to(Path.cwd()) for mod in (app,tuagent))'
mkdir -p build
(cd frontend && npm ci)
```

后端使用 [pytest 夹具](../../backend/tests/conftest.py)的临时 SQLite、密钥和独立存储。性能夹具也只用新建测试库。报告在本工作树 `build/` 下分次保存。先执行各自 Plan 的专项回归，再执行全套。

```bash
python -m pytest backend/tests -q
ruff check backend
python -m unittest discover -s tests -v
ruff check .
(cd frontend && npm run typecheck && npm run lint && npm run test && npm run build)
```

### 浏览器与隔离服务

先在未设置 `VITE_API_BASE_URL` 时完成构建。确认 4173 空闲，选择可用回环端口作为后端，安装缺少的匹配浏览器。仅在预览进程指定代理目标。下例在子 Shell 中启动一次测试，退出时只关闭本次进程。语音开关只作用于临时 FastAPI，不传给后端全套测试。

```bash
(
  set -eu
  export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
  export PLAYWRIGHT_BROWSERS_PATH="$PWD/build/browsers"
  (cd frontend && npx playwright install chromium --only-shell)
  tmp=$(mktemp -d "$PWD/build/e2e.XXXXXXXX")
  port=$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
  (
    export APP_DATABASE_URL="sqlite+aiosqlite:///$tmp/test.sqlite3"
    export STORAGE_DIR="$tmp/storage" DEFAULT_MANUAL_INDEX_DIR="$tmp/baseline" VOICE_ENABLED=false
    export JWT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
    python -m alembic -c backend/alembic.ini upgrade head
    exec python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port "$port" --no-access-log
  ) > "$tmp/server.log" 2>&1 &
  server=$!
  trap 'kill "$server" 2>/dev/null || true; wait "$server" || true' EXIT
  url="http://127.0.0.1:$port"
  curl -fsS --retry 20 --retry-delay 1 --retry-connrefused "$url/api/v1/health" > "$tmp/health.json"
  cd frontend
  VITE_API_BASE_URL="$url" npm run test:e2e
)
```

## 交接与集成

各自维护同名 Progress 和相关契约，按[文档规则](../README.md)以验收当天的下一可用编号在 `docs/evidence/quality/` 建报告，登记验收与任务索引。记录测试条件、结果、限制、日志路径和回退办法。核对本地链接、计划配对及 `git diff --cached --check` 后原子提交。禁止提交数据库、私有资料、原始日志或凭证。

集成会话独立复审后按授权办理 PR。008 合入后复核其提交、工作台刷新入口、合并示例与测试结果，再启动 009。清理前先将有用的本地资产复制到仓库外 `../TuAgent-assets/reports/batch-c/`，校验 SHA256，确认远端已合入。010 另核对真实模型授权、预算、独立留出和部署测试条件。

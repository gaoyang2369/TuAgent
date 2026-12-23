# 006 手册多索引、建库与知识库页面 · 2026-12-23

[专项进度](../../progress/2026-12-23-006-embedding-runtime.md) · [手册契约](../../architecture/2026-11-30-007-api-manuals.md) · [冻结四组对照](2026-12-23-013-embedding-benchmark.md)

本轮使用临时 SQLite、独立存储、合成 PDF 与固定的 Ollama 响应。调用 SDK 的真实向量构建、重载和排序，验证 Web 路由与权限。模拟向量固定为两维，仅检验行为。每个用例独立运行一次。无在线服务、生产数据、生成模型或计费。后端变更为 `c7351c6`、`a2e363d`，页面与对应测试同本记录提交。

## 首个对照

在 `78e6b3a` 将两份 status=ok、各含一个不同引用的合成结果交给 combined。两路都请求 rrf。交换输入顺序，基线两次均返回两条命中，概要只保留第一路，均没有分路明细。

| 顺序 | 基线实际模式与原因 | 修复后概要 | 修复后的分路 |
|---|---|---|---|
| 向量、规则 | rrf，空 | mixed，embedding_timeout | global 用 rrf，private 用 hybrid_concepts 并记超时 |
| 规则、向量 | hybrid_concepts，embedding_timeout | mixed，embedding_timeout | 同样的两路，按输入次序记录 |

[专项测试](../../../backend/tests/test_manual_runtime.py)覆盖顺序交换、实时权限和文件切换。[原手册回归](../../../backend/tests/test_manuals.py)继续核对查码、同源去重、跨索引多码、删除、引用验证与预览。

## 验证结果

| 条件 | 观察 |
|---|---|
| 配置与索引 | 关闭向量配置后仅用 hybrid_concepts，无回退。启用时请求 rrf，正常为 rrf。空目录、版本不符或代码缺失不会冒充向量成功。 |
| 降级 | 缺文件、损坏、旧语料矩阵、断网、超时和模型摘要不符分别记录 vector_cache_missing、vector_cache_invalid、vector_corpus_mismatch、embedding_unavailable、embedding_timeout、embedding_model_mismatch。修复摘要后新 Run 恢复 rrf。 |
| 部分可用 | 损坏共享 SQLite 而私有命中时保留私有证据并置 partial。错误加空索引时返回失败。两路均空和适用索引无结果有不同状态。 |
| 作用域 | 两个用户分别只能查到共享及自己的私有内容。共享 SQLite 存在时优先共享，缺失且默认库存在才选择 baseline。游客无私有权限。 |
| 发布与回滚 | 暂存向量时旧索引仍可读。暂停在 SQLite 已换、矩阵未换的窗口，旧条目按规则返回并记录语料不匹配。业务事务未提交的新资料不可见。注入替换失败后旧矩阵和 SQLite 恢复配对。 |
| 重建 | 未生成矩阵不能标成功。向量重建超时后最近任务失败，旧文件逐字节保持一致，仍可用 rrf。规则重建移除矩阵，再次向量重建恢复。重建时发现 PDF 缺失会清除有效条目和向量标记，拒绝旧命中。 |
| 删除与撤权 | 最后一本删除后两个文件消失，旧执行器返回空。删除发生在向量计算期间，返回前复核会拒绝过期引用。撤销工程师角色后，原执行器的搜索和查码均不再返回私有引用。 |
| 知识库 | 上次发布的条目、含向量或仅规则索引与最近构建状态分列，初次失败显示尚未建成。页面提示可能回退，实际路径见工具回执。清空登录状态后不展示私有行。 |

## 命令与范围

Linux x86_64、Python 3.12.9、Ruff 0.15.21、Node 22.23.2。根目录激活独立虚拟环境，前端在 frontend 目录运行。

| 命令 | 结果 |
|---|---|
| `python -m pytest backend/tests/test_manual_runtime.py backend/tests/test_manuals.py backend/tests/test_agent_factory.py -v` | 32 通过 |
| `python -m pytest backend/tests -v` | 187 通过，104 条既有 Alembic 反射 users 表匿名 CHECK 的警告 |
| `python -m unittest discover -s tests -v` | 242 通过 |
| `ruff check backend`、`ruff check .` | 通过 |
| `npm ci`、`npm run typecheck`、`npm run lint`、`npm run build` | 通过，Vite 提示部分分块超过 500 kB |
| `npm run test` | 29 个文件共 269 通过，无未处理错误 |
| `npm run test:e2e` | 44 通过，含手册上传、任务轮询、预览及桌面和移动布局 |

首轮前端用例在注销后访问空用户，已修复并增加注销断言。Playwright 首次探测受代理影响，本机缓存浏览器版本不匹配，临时浏览器试跑还缺独立 FastAPI 健康端点。另一次试跑在最近会话加载前按下回车，导航超时。知识库快捷命令用例增加索引标签和回退提示检查，等待最近会话选项可见后再按回车。Lint 与浏览器测试串行运行，避免扫描 Playwright 的临时脚本。最后在本 Worktree 的 build 目录安装匹配的 Chromium 1255，回环地址绕过代理。独立 FastAPI 使用新端口、临时密钥与迁移至 head 的测试业务库，预览进程经 VITE_API_BASE_URL 指向该实例。浏览器用例主要使用模拟接口，真实健康检查只读测试库。未接入真实诊断模型、工业遥测或部署环境，未验证多进程并发写入或操作系统崩溃恢复。

# Phase 5 终期验收报告

[Web 平台 Phase 0～5 · 任务进度](../../../progress/2026-11-30-001-web-platform.md) · `bea0af8`

验收日期：2026-12-01（北京时间）。范围：容器配置、安全复查、本机真实全栈链路、项目展示文档与本地 Git 提交。Phase 0～5 的本次交付范围完成；Docker 运行态验证按任务明确的环境例外保留外部执行项。

## 变更边界

- 未修改 `src/tuagent/`、根 `pyproject.toml`、数据库模型或迁移，不新增核心 Web 依赖。
- 后端仅增加 `Content-Disposition` CORS 暴露头、拒绝通配符 origin 的配置校验和安全回归；其余为部署文件、验收脚本和工程文档。
- 没有修改 `.env`、`backend/.env`、`.env.local` 或现有用户数据。真实验收使用已配置的后端环境；本次 JWT、模型密钥均非空，无临时替换密钥。
- 遥测查询使用 `dcma.sim_f30002_overvoltage`，经既有 SDK 只读接口访问，没有执行任何遥测写入。

## 全仓回归

| 命令 | 环境 / 结果 |
|---|---|
| `python -m unittest discover -s tests` | Python 3.13.13，125 项通过，9.289 秒 |
| `ruff check .` | Ruff 0.15.21，全仓通过 |
| `backend/.venv/Scripts/python.exe -m pytest backend/tests -v` | pytest 9.2.0，44 项通过，20.70 秒 |
| `backend/.venv/Scripts/ruff.exe check backend` | Ruff 0.17.6，通过 |
| `npm run typecheck` | TypeScript strict，通过 |
| `npm run lint` | 0 error / 0 warning；包含新增 live acceptance 脚本 |
| `npm run test` | 8 文件、23 项通过，4.38 秒 |
| `npm run build` | Vite 7.3.8，2460 modules，6.24 秒，通过 |
| `backend/.venv/Scripts/python.exe deploy/validate_config.py` | YAML、20 个后端配置字段、构建上下文/COPY 源、卷/端口、代理指令及 Git 敏感路径检查通过 |
| `backend/.venv/Scripts/python.exe deploy/live_acceptance.py --run` | 真实 Chromium + HTTP + 本地配置的数据库/模型，全流程通过，无 API mock |
| `git diff --check` | 通过 |

Ruff 版本延续前阶段验证环境：全仓使用 0.15.21，后端使用 0.17.6；不将较新版 Ruff 对既有核心代码的风格差异混入本阶段。核心测试输出包含故意注入的断连/工具异常日志，最终结果为 OK。前端图表包仍有约 591.04 kB（gzip 200.27 kB）的非阻塞构建提示。

## 安全复查

| 检查项 | 结果与依据 |
|---|---|
| 路由鉴权覆盖 | OpenAPI 共 36 个业务操作，仅 health/register/login/refresh 四个公开；其余 32 个包含 HTTPBearer 且实际匿名请求被拒绝。3 个管理员操作额外验证普通工程师返回 403；人工核对路由的 `CurrentUser/Admin` 依赖 |
| CORS | 默认明确 origin；`*` 与 `https://*.example.com` 被配置校验拒绝。允许 origin 可读 Content-Disposition/Content-Range 等头，未知 origin 预检返回 400，无 allow-origin |
| IDOR | Session/Message/Diagnosis/Trace 由 Service 归属查询；私有手册仅读 owner，全局写入限 admin。既有跨用户查询/下载/重建/删除、会话控制与 Trace 回归全部通过 |
| 凭据与错误响应 | 用户响应无 password_hash；Refresh Token 只存哈希，原子 UPDATE 单次认领；校验错误只含字段位置，未将输入密钥回显。JWT 至少 32 字符；密码维持现行 8～256 字符规则和 Argon2，不声称已实现强复杂度策略 |
| 文件上传 | PDF 魔数/扩展名/大小检查、同域 SHA-256 去重、UUID 磁盘路径、隔离索引与失败发布回滚测试通过；路径穿越文件名只用于显示 |
| 数据源隔离 | 配置拒绝业务 URL 指向 `dcma`/遥测库，SDK 只读事务与白名单；部署文档要求遥测专用 SELECT 账号。本次未修改数据库授权 |
| Git 与镜像敏感路径 | `git ls-files` 未发现实际环境文件、storage、数据库文件、node_modules。`.dockerignore` 排除全部 `.env*`（包括带空格的备份名）、虚拟环境、缓存、上传和本地索引；仅提交模板 |

FastAPI 的 `/docs`、`/redoc` 和 `/openapi.json` 是既有公开文档路由，不属于业务数据接口；本次路由审计不宣称关闭了它们。该复查不等同于第三方渗透测试或依赖漏洞认证。

## 容器静态核验

- 后端：`python:3.12-slim`；安装核心指定 extras 与独立 `./backend`；UID/GID 10001、可写 `/app/storage`；health 检查实际业务库；单 worker 启动前等待业务库并执行 Alembic。入口在进程替换前迁移，迁移失败不提供业务服务。
- 前端：`node:22-alpine` 执行 npm ci/build，`nginx:1.27-alpine` 接收 dist 与代理配置；仅入口默认发布 8080。
- Compose：20 个后端环境名称全部对应 `Settings/DatabaseSettings`；`mysql` profile 配合模板默认启动 MySQL 8.0，清空 profile 并改业务 URL 可切外部库；业务/文件命名卷分别持久化，遥测始终外置。
- Nginx：SSE HTTP/1.1、Connection 空值、无响应缓冲/缓存、600 秒读超时、chunked、Range/If-Range、110m 上传上限、静态长缓存、SPA 回退与三项安全响应头均已核对。
- 静态脚本检查 YAML 结构、COPY 源是否存在且未被忽略、关键环境模板、端口/卷和指令完整性。**它不是 Docker Compose 官方运行解析器或 Nginx 语法检查器。**

本机未安装 `docker`，没有构建镜像、启动容器或执行 `nginx -t`。**容器构建与运行态验证需在装有 Docker 的主机执行 `docker compose up --build`**；本仓库配置文件使用 `.env.docker` 时执行 `docker compose --env-file .env.docker up --build`。代理缓冲、镜像依赖解析、容器卷权限、启动顺序及重启持久性须在那里实测，不能用本地 Vite 代理验收替代。

## 真实端到端结果

环境：Node v24.11.0、npm 11.6.1、Playwright Chromium；真实 Uvicorn 8000 和 Vite 生产构建 preview 4173。所有业务操作通过浏览器或 HTTP 驱动；没有 `page.route` 拦截、fake provider、伪造接口结果或直接插入诊断记录。

1. **健康与登录**：4173 `/api/v1/health` 经 Vite 代理到后端返回 200，`checks.app_database=ok`；浏览器真实注册临时工程师并自动登录，进入工作台。只在内存传递随机密码和令牌。
2. **遥测与图表**：通过真实 events 找最近可确认触发，建立固定窗口会话；窗口为 T−120 秒至 T+30 秒（右边界加 1 毫秒）。四信号 series 返回 **51 点、1 个故障标记**；ECharts Canvas 正常显示，健康摘要与图使用相同边界。
3. **手册与 Range**：生成 **275,038 字节、两页**的合成 SINAMICS 格式 PDF，明示 `ACCEPTANCE TEST ONLY`；通过 UI multipart 上传私有作用域，仅解析第 1 页，关闭可选向量。202 后轮询至 `ready/succeeded`，**1 条故障条目**。真实 PDF.js 加载、翻页和 206 Range 成功，观察到 **4 次 206**（包括非初始探测的范围请求）；视觉检查第一页文字和排版正常。
4. **真实模型**：本地 `LLM_API_KEY` 已配置，执行一次真实诊断；未跳过。SSE 观察到 `run_start=1`、`turn_start/turn_end=7`、`assistant_tool_calls=6`、`tool_start/tool_end=11`、`text_delta=1351`、`ping=1`、`diagnosis_record=1`、`run_end=1`。
5. **落库闭环**：会话读取到 **19 条消息、1 份诊断归档**；Trace 状态 `completed`，存在跨度数据，累计 **155,203 Token**（各轮累计，由服务返回；不是单次上下文长度，也不是费用估算）。工具卡与 Trace 面板正常渲染，浏览器 `pageerror=0`。
6. **删除与清理**：测试手册 DELETE 成功，随后详情返回 404。后端正常停止后，按精确的随机用户名与邮箱删除临时账号，利用外键级联；users/sessions/refresh_tokens/run_traces/diagnosis_records/manuals/manual_jobs/messages 的该账号关联行均为 **0**。私有 PDF/索引目录及系统临时 PDF/日志已删除，端口 8000/4173 无监听。

验收脚本调试前两轮分别修正了 `latest_confirmed_trigger.trigger.timestamp_ms` 字段读取及弹窗翻页按钮定位；未调用模型，每轮均完成账号/文件/端口清理。安全覆盖测试修正了新版 FastAPI 懒路由枚举方式，改为 OpenAPI + 实际 HTTP 拦截校验，并为上传路由提供有效 multipart，避免把格式错误误判为鉴权结果。上述均为验收脚本修正，没有改变业务契约。

## 展示与交接

已人工查看并确认两张 2640×1650 高清截图不含真实账号、密码或内网地址：

- [真实工作台](../../../assets/live-workbench.png)：模拟设备数据与模型报告，明确说明合成手册的使用边界。
- [PDF 原文预览](../../../assets/live-manual-preview.png)：测试文档标识、版式、页码与浏览器预览。

[README](../../../../README.md) 已升级为全栈入口；[部署说明](../../../architecture/2026-12-01-001-deployment.md) 提供 Compose/外部库/迁移/持久化命令；[展示与简历资料](../../../product/2026-12-01-001-showcase-and-resume-brief.md) 提供五条项目亮点、面试问答和两分钟脚本。状态与计划已同步。

未覆盖：Docker/Nginx 容器运行、真实厂家大 PDF 和在线向量模型、生产设备控制、多用户容量与长期稳定性。遥测为数据库中的模拟源；工具证据核验只能验证引用与回执一致，不能把候选因果解释升级为现场确认。后续生产化需补齐上述环境验证，保持单实例约束，并配置 HTTPS、备份与正式手册。

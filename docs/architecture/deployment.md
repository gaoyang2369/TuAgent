# 部署与运维入口

## 运行边界

`docker-compose.yml` 使用仓库根目录作为两份镜像的构建上下文。入口为 Nginx `8080:80`；后端 8000 和 MySQL 3306 不发布到宿主机。业务库与遥测库独立：应用仅在 `APP_DATABASE_URL` 对应数据库读写，外部 `dcma` 通过专用只读账号接入。Compose 不创建或填充遥测模拟表。

后端必须保持 **一个容器副本、一个 ASGI worker**。活跃运行注册表、会话锁、手册任务和索引写锁均为进程内状态，不能通过增加 worker/replica 实现横向扩容。迁移也只由这个实例执行。

## Docker Compose

仓库根目录执行（PowerShell）：

```powershell
Copy-Item .env.docker.example .env.docker
# 编辑 .env.docker，配置以下参数后启动
docker compose --env-file .env.docker up --build -d
docker compose --env-file .env.docker ps
Invoke-RestMethod http://localhost:8080/api/v1/health
```

首次配置：

| 配置 | 要求 |
|---|---|
| `COMPOSE_PROFILES=mysql` | 启动自托管 MySQL 8.0；业务库/非 root 用户均为 `tuagent_app` |
| `MYSQL_ROOT_PASSWORD`、`MYSQL_PASSWORD` | 分别生成不同的随机密码，不可留空；后者仅用于应用业务库 |
| `APP_DATABASE_URL` | 模板中的 `replace_me` 改为 `MYSQL_PASSWORD`，URL 中特殊字符须百分号编码；服务名为 `mysql` |
| `JWT_SECRET_KEY` | 至少 32 字符随机密钥；可用 `python -c "import secrets; print(secrets.token_urlsafe(48))"` 生成 |
| `TELEMETRY_MYSQL_*` | 外部 `dcma` 连接，账号只授予 SELECT；容器访问宿主机使用 `host.docker.internal` |
| `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_DEFAULT_MODEL` | 模型服务；未配置密钥时诊断返回 `503 MODEL_UNAVAILABLE`，其他页面仍可使用 |
| `PUBLIC_API_BASE_URL` | 用户实际访问的 Nginx 地址，例如 `http://localhost:8080`；影响手册引用 URL |
| `CORS_ORIGINS` | 同源部署为 `[]`；分域时使用 JSON 数组明确列出 origin，拒绝通配符 |
| `OLLAMA_BASE_URL`、`EMBEDDING_MODEL` | 可选向量服务；空地址时仍支持规则检索 |

`.env.docker` 只用于 Compose 插值；镜像不复制任何 `.env*` 文件。保留单引号包裹包含 `$` 的字面密钥，避免 dotenv 插值。更新已有 MySQL 卷时，修改这些初始化环境变量不会自动重设库内密码，须走数据库密码轮换流程。

接入已有业务 MySQL：将 `COMPOSE_PROFILES` 设为空，将 `APP_DATABASE_URL` 改为已有业务库的异步 URL（`mysql+aiomysql://...`）。外部库须预先存在，迁移账号需具有建表权限。停止原有 bundled MySQL 容器后再切换，不删除其数据卷。不得将 URL 指向 `dcma`；配置校验会拒绝此情况。此模式不要求填写两个 `MYSQL_*PASSWORD`。

后端启动入口 `deploy/start_backend.py` 最多等待业务库 90 秒，执行 `alembic upgrade head` 成功后使用 `exec` 启动 Uvicorn。该等待逻辑同时适用于 bundled 和外部 MySQL；Nginx 等待后端健康。非 root UID/GID 为 10001，镜像预创建并赋权 `/app/storage`，首次挂载的命名卷沿用目录权限。

显式迁移与管理员初始化：

```powershell
docker compose --env-file .env.docker run --rm --entrypoint alembic backend current
docker compose --env-file .env.docker run --rm --entrypoint alembic backend upgrade head
# 密码由部署者替换，勿把含真实密码的命令放入文档或提交
docker compose --env-file .env.docker exec backend python -m app.cli seed-admin --username admin --email admin@example.com --password "REPLACE_WITH_RANDOM_PASSWORD"
```

迁移回滚命令为 `alembic downgrade <目标版本>`；首版回滚到 `base` 会删除业务表，须先停流量并备份。不要通过重新创建卷回滚业务数据。

## 持久化与代理

- `tuagent_mysql` 保存应用业务库；`tuagent_storage` 保存 PDF、隔离索引及可选 `/app/storage/baseline/index`。默认镜像不包含本地 `.manual` 基线，可通过知识库上传正式手册。
- 后端会在停止时等待运行结算和建库任务，Compose 提供 120 秒宽限。超时强停的任务可在下次启动后显式重建；当前不是跨进程持久化任务队列。
- Nginx `/api/` 保留完整 API 路径、Authorization 和 Range/If-Range。关闭响应缓冲与缓存，HTTP/1.1，读超时 600 秒。静态 `/assets/` 缓存一年，`index.html` 要求重新验证，深链回退到 SPA。
- Nginx 上传上限 110 MiB，为后端默认 100 MiB PDF 限额预留 multipart 开销。修改后端上限时同步调整代理上限。
- 代理统一添加 `nosniff`、`SAMEORIGIN` 与 `strict-origin-when-cross-origin`。生产 HTTPS 需在入口配置证书或外部 TLS 终结；当前交付配置监听 HTTP。
- `docker compose --env-file .env.docker down` 停止服务但保留卷。备份须同时包含业务库与 `tuagent_storage`，恢复时核对 `alembic current` 和 PDF/索引引用。不要随意执行 `down -v`。

## 验证与复现

本次机器无 Docker 命令，**容器构建与运行态验证需在装有 Docker 的主机执行 `docker compose up --build`**（本仓库使用 `.env.docker` 时补上 `--env-file .env.docker`）。本次完成 YAML、镜像 COPY 源、配置字段、端口、卷和 Nginx 指令的静态核验，没有运行 `nginx -t` 或伪造容器日志。

```powershell
backend/.venv/Scripts/python.exe -m pip install -r deploy/requirements-validation.txt
backend/.venv/Scripts/python.exe deploy/validate_config.py
# 以下命令会注册临时游客，在业务库将该验收账号设为工程师并分配 DEV-03，上传 PDF 并调用已配置模型。
# 先构建 frontend，并安装浏览器：在 frontend/ 执行 npx playwright install chromium
backend/.venv/Scripts/python.exe deploy/live_acceptance.py --run
```

真实验收脚本使用 `backend/.env`，要求 8000/4173 空闲和已有业务库迁移；不会停止用户已有服务。脚本仅删除自己随机生成、用户名与邮箱均精确匹配的临时账号，校验全部外键级联结果，并验证待删除的用户目录位于配置的 `storage/manuals/users/` 下。截图仅含临时演示身份、模拟设备与合成测试 PDF；原件与日志位于系统临时目录，结束后删除。异常退出主机或断电不在 `finally` 清理保障内，应检查临时账号与目录。

Docker 主机还需验证：`docker compose ... config --quiet`、`exec frontend nginx -t`、健康检查、SPA 深链刷新、真实 SSE 逐帧到达、中止结算、大 PDF 上传/Range、容器重启后数据持久性。配置审查参考 [Compose 启动顺序](https://docs.docker.com/compose/how-tos/startup-order/)、[Compose profiles](https://docs.docker.com/compose/how-tos/profiles/) 与 [Nginx 代理模块](https://nginx.org/en/docs/http/ngx_http_proxy_module.html#proxy_buffering)。

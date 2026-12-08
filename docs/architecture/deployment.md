# 部署与运维入口

## 运行边界

`docker-compose.yml` 使用仓库根目录作为两份镜像的构建上下文。入口为 Nginx `8080:80`；后端 8000 和 MySQL 3306 不发布到宿主机。业务库与遥测库独立：应用仅在 `APP_DATABASE_URL` 对应数据库读写，外部 `dcma` 通过专用只读账号接入。Compose 不创建或填充遥测模拟表。

后端必须保持 **一个容器副本、一个 ASGI worker**。活跃运行注册表、会话锁、手册任务和索引写锁均为进程内状态，不能通过增加 worker/replica 实现横向扩容。迁移也只由这个实例执行。

## 从 Windows 迁到已有业务 MySQL 的 Linux 主机

如果 Windows 后端一直连接目标 Linux 上的业务库，切换时继续使用同一个库，现有账号及历史数据随即生效。下列步骤适用于私下传输的一体迁移包，包内 `TuAgent-migration/TuAgent/` 为项目，`TuAgent-migration/volume.tar` 保存卷根目录下的 `manuals/`、`baseline/` 和 `voice_models/`。普通 `git archive` 只包含受版本管理的源码。

1. 通过 SSH 上传迁移包，在服务器首次部署到新的空目录。保留系统已有的 Docker Engine 和 Compose 插件。

   ```bash
   umask 077
   mkdir ~/tuagent-cutover && tar -xzf ~/TuAgent-linux-migration.tar.gz -C ~/tuagent-cutover
   cd ~/tuagent-cutover/TuAgent-migration/TuAgent
   chmod 600 .env.docker
   nano .env.docker
   ```

2. 迁移包内的 `.env.docker` 已选用外部 MySQL、容器内语音模型路径和 CPU 语音镜像。填写原业务库的 `APP_DATABASE_URL`、`JWT_SECRET_KEY`、`LLM_*`、`TELEMETRY_MYSQL_*` 以及浏览器实际使用的 `PUBLIC_API_BASE_URL`。需要沿用配额计价、向量服务等自定义设置时也将对应值转入此文件。`COMPOSE_PROFILES` 保持为空。应用业务库和只读遥测库各用自己的连接，宿主机用 `host.docker.internal` 或可达的内网地址。原业务库 URL 中已有的百分号编码可原样保留，含字面 `$` 的私有值用单引号包住。

3. 在项目目录同一个 Bash 会话检查服务列表（应只有 `frontend` 和 `backend`）、构建镜像并读取原业务库的迁移版本。后端正式启动时才执行升级。

   ```bash
   dc() { docker compose --env-file .env.docker "$@"; }
   dc config --quiet && dc config --services
   dc build
   dc run --rm --no-deps --entrypoint alembic backend current
   ```

4. 恢复文件到首次部署的空存储卷。这条命令以应用的 UID 10001 解包，保留手册的用户目录，并在目标卷已有文件时停止以避免覆盖。包在 Windows 上生成后如有上传、删除或重建手册，切换前须同步最新文件。

   ```bash
   dc run --rm --no-deps -T --entrypoint sh backend -ec '
     cd /app/storage
     test -z "$(find . -mindepth 1 -maxdepth 1 -print -quit)" || { echo "存储卷已有数据，请先核对" >&2; exit 1; }
     tar --no-same-owner -xf -
     test -s baseline/index/manuals.sqlite3
     test -s voice_models/kws/keywords.txt
     test -s voice_models/sense-voice/model.int8.onnx
   ' < ../volume.tar
   ```

5. 确认业务库有可恢复的备份，在 Windows 停止原后端，随后在 Linux 执行：

   ```bash
   dc up -d --wait
   dc ps
   curl -fsS http://127.0.0.1:8080/api/v1/health
   dc exec backend alembic current
   ```

   使用原管理员登录 `/admin`。用原手册所属账号打开旧 PDF，在工作台测试唤醒和转写。远程麦克风使用 HTTPS，也可以从 Windows 运行 `ssh -L 18080:127.0.0.1:8080 user@server` 后访问 `http://localhost:18080`。若启动失败，在同一会话运行 `dc logs --tail=100 backend`。

## Linux 首次部署（Docker Compose + 本地语音）

以下步骤使用 Linux 上的 Docker Engine、Compose 插件和 Bash，默认新建业务 MySQL，使用 CPU 运行唤醒词和语音转写。

### 1. 准备源码与私有数据

服务器能访问包含本次部署改动的 Git 提交时，克隆该版本即可。如果提交只在 Windows 本机，先在仓库根目录用 PowerShell 导出当前提交，再通过 SSH 传输。将示例中的 SSH 用户和服务器名换成实际值。

```powershell
git archive --format=tar.gz --prefix=TuAgent/ --output="$env:TEMP/TuAgent-src.tar.gz" HEAD
scp "$env:TEMP/TuAgent-src.tar.gz" user@server:~/
```

在 Linux 上第一次部署到新的目录时执行：

```bash
tar -xzf ~/TuAgent-src.tar.gz -C ~
cd ~/TuAgent
docker version
docker compose version
umask 077
cp -n .env.docker.example .env.docker
chmod 600 .env.docker
```

| 内容 | Linux 上的处理 |
|---|---|
| 源码、迁移、前端资源、模型下载脚本 | 均随 Git 提交或源码归档提供，镜像构建时安装依赖。Windows 的 `.venv`、`node_modules` 和 `dist` 可留在本机 |
| 私有配置 | 在服务器的 `.env.docker` 填入下节参数。按需从 `backend/.env` 转录模型服务、遥测连接等值。根目录 `.env.local` 供独立 CLI 使用 |
| `storage/voice_models/` | 第 3 步在服务器下载。含自定义关键词或服务器下载受限时可单独复制已有模型 |
| 账号、角色、会话、诊断和手册元数据 | 存在原应用业务 MySQL。需要保留时，备份后将整个业务库恢复到目标库，或连接可达的原业务库；启动新版本前确认可回滚，启动入口会自动迁移 |
| 已上传 PDF 和索引 | 保留历史知识库时，把与业务库同一备份时点的 `storage/manuals/` 恢复到卷的 `/app/storage/manuals/`，保留子目录和 UID 10001 的读写权限。启用了运行回放时一并迁移其存储文件 |
| 内置基线手册 | 如需复用 Windows 上的基线检索与原页预览，复制 `.manual/index/` 至卷内 `/app/storage/baseline/index/`，将对应版次的基线 PDF 放在 `/app/storage/baseline/` |

### 2. 填写服务器配置

编辑 `.env.docker`。自托管业务库保留 `COMPOSE_PROFILES=mysql`，分别填写 `MYSQL_ROOT_PASSWORD`、`MYSQL_PASSWORD` 和 `JWT_SECRET_KEY`；将 `APP_DATABASE_URL` 中的 `replace_me` 换成同一个业务用户密码。可分别运行 `openssl rand -hex 32` 生成三个独立的值。复用已有业务库时按下方“接入已有业务 MySQL”设置。

填写 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_DEFAULT_MODEL`，并将 `TELEMETRY_MYSQL_*` 指向 Linux 容器可达的只读遥测库。若 `dcma` 仍在 Windows 机器上，填写该机器可达的内网地址，确认数据库监听、只读账号授权和防火墙允许这台服务器连接。`host.docker.internal` 在此 Compose 中指向 Linux Docker 宿主机。

将 `PUBLIC_API_BASE_URL` 设置为用户浏览器实际访问的地址。同源部署保留 `CORS_ORIGINS=[]`。将模板中对应语音项的值改为：

```dotenv
INSTALL_LOCAL_VOICE=true
VOICE_ENABLED=true
VOICE_KWS_PROVIDER=local_sherpa
VOICE_LOCAL_KWS_MODEL_DIR=/app/storage/voice_models/kws
VOICE_LOCAL_KWS_KEYWORDS_FILE=/app/storage/voice_models/kws/keywords.txt
VOICE_ASR_PROVIDER=local_sherpa
VOICE_LOCAL_ASR_MODEL_DIR=/app/storage/voice_models/sense-voice
VOICE_LOCAL_ASR_NUM_THREADS=2
VOICE_LOCAL_PRELOAD=true
```

`INSTALL_LOCAL_VOICE` 是构建参数，改变它后需重建后端镜像。模板默认使用云端 ASR。本地模式下的 ASR 和唤醒均在后端 CPU 运行，语音模型路径固定为容器内路径。Docker 镜像采用 Python 3.12；固定的 Sherpa 版本提供 Linux x86-64 和 ARM64 的预编译包。[Sherpa 发行包](https://pypi.org/project/sherpa-onnx/2.0.3/)

### 3. 准备模型、启动并验证

在仓库根目录的同一个 Bash 会话执行。模型准备命令使用后端镜像的 UID 10001 写入命名卷，独立于业务库迁移。已有完整模型时可重复执行。

```bash
dc() { docker compose --env-file .env.docker "$@"; }
dc config --quiet
dc build
dc run --rm --no-deps --entrypoint python backend scripts/setup_local_voice.py
dc up -d --wait
dc ps
dc exec frontend nginx -t
curl -fsS http://127.0.0.1:8080/api/v1/health
dc exec backend alembic current
```

若使用其他 `HTTP_PORT`，相应调整上面的端口。若选择复制已有模型，先将 `storage/voice_models/` 传至服务器项目的同名目录，确保其文件对 UID 10001 可读。在上面的 `dc build` 和 `dc up` 之间用下面这条命令**替换下载步骤**：

```bash
dc run --rm --no-deps -v "$PWD/storage/voice_models:/models:ro" --entrypoint sh backend -c 'mkdir -p /app/storage/voice_models && cp -R /models/. /app/storage/voice_models/'
```

新业务库需要创建管理员；复用已有库时可使用原管理员账号。以下命令在 Bash 提示输入密码：

```bash
read -rsp '新管理员密码（至少 8 个字符）: ' admin_pw && echo
dc exec -T backend python -m app.cli seed-admin --username admin --email admin@example.com --password "$admin_pw"
unset admin_pw
```

登录后打开 `/admin`。验证语音时，在工作台开启“语音待命”，允许麦克风，查看已登录请求 `/api/v1/voice/config`，预期 `asr_provider=local_sherpa`、`asr_available=true`、`kws_mode=server_ws`。说“你好小图”后接一句问题，检查是否唤醒并转写。排查启动或预热错误用 `dc logs --tail=100 backend`。

远程浏览器使用 HTTPS，前置代理需转发唤醒 WebSocket 的 Upgrade。首次测试也可在自己的电脑执行 `ssh -L 18080:127.0.0.1:8080 user@server`，保持连接，在浏览器访问 `http://localhost:18080`；此时可将 `PUBLIC_API_BASE_URL` 设为同一地址。项目内 Nginx 已配置语音 WebSocket 代理。

## Docker Compose 通用参数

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

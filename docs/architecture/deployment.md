# Linux Docker 部署与迁移指南

本文说明如何用 Docker Compose 将 TuAgent 部署到 Linux 服务器。最常见的场景是**直接部署到业务 MySQL 所在的 Linux 服务器上**（复用现有账号和历史数据），也支持在全新服务器上用 Docker 自建 MySQL。

---

## 1. 先了解 4 个运行边界

1. **对外入口**：默认只开放 Nginx 的 `8080` 端口（可通过 `HTTP_PORT` 修改）；后端 `8000` 和容器内 MySQL `3306` 不直接暴露到宿主机。
2. **双库隔离**：业务库（`APP_DATABASE_URL`，读写）与工业遥测库（`dcma`，只读）必须独立。Compose 不会创建或修改 `dcma`。
3. **单实例运行**：后端必须保持 **1 个容器、1 个 Uvicorn worker**（活跃会话锁、SSE 注册表、PDF 建库任务锁均在进程内存内）。迁移期间请先停掉旧机器上的后端，再启动 Linux 后端。
4. **持久存储**：所有运行时文件（用户上传 PDF、手册索引、基线手册、本地语音模型）都保存在 Docker 命名卷 `tuagent_storage`（挂载在容器 `/app/storage`，运行用户 UID `10001`）。

---

## 2. 迁移到 Linux 需要带过去什么？

只需准备 **3 样东西**，**不要**拷贝 Windows 本机的 `.venv/`、`frontend/node_modules/`、`frontend/dist/`、`__pycache__/` 或 `.manual/` 下的评测缓存。

| 类别 | 要移过去的内容 | 说明 |
|---|---|---|
| **1. 项目源码** | 整个 Git 仓库代码 | **推荐直接 `git push` 后在 Linux `git clone`**；如果服务器无法访问 Git，可在 Windows 打包源码后上传 |
| **2. 环境变量文件** | 服务器上的 `.env.docker` | 在 Linux 项目根目录从 `.env.docker.example` 复制一份，对照 Windows 的 `backend/.env` 填入密钥和数据库连接 |
| **3. 运行期数据**（按需迁移） | ① `storage/manuals/`<br>② `.manual/g120-cu240be-2-0223-en.pdf` 与 `.manual/index/` 下的 `manuals.sqlite3`、`manual-vectors.npz`<br>③ `storage/voice_models/` | ① **已上传手册**（复用原业务库时必须迁移，否则旧 PDF 无法预览）<br>② **内置基线手册与索引**（需要保留内置基线原页预览时迁移）<br>③ **本地语音模型**（约 250 MB；可直接传过去，也可在 Linux 跑脚本重新下载） |

> 业务数据库本身已经在这台 Linux 服务器上时，**无需导出/导入 SQL**，直接让后端容器连它即可。启动时后端会自动检查并执行 `alembic upgrade head`。

---

## 3. 场景 A：部署到已有业务 MySQL 的 Linux 服务器（推荐）

前提：Linux 服务器已安装 Docker Engine 和 Docker Compose 插件（可执行 `docker compose version` 验证）。

### 第 1 步：把代码放到服务器

**方式 1（推荐，方便以后 `git pull` 更新）**：

```bash
git clone https://github.com/gaoyang2369/TuAgent.git ~/TuAgent
cd ~/TuAgent
```

**方式 2（离线传输）**：在 Windows 仓库根目录导出纯净源码包，再用 `scp` 或 Xftp/MobaXterm 传到服务器解压：

```powershell
# Windows PowerShell
git archive --format=tar.gz --prefix=TuAgent/ --output="$env:TEMP/TuAgent-src.tar.gz" HEAD
scp "$env:TEMP/TuAgent-src.tar.gz" user@你的服务器IP:~/
```

```bash
# Linux 服务器
tar -xzf ~/TuAgent-src.tar.gz -C ~
cd ~/TuAgent
```

### 第 2 步：创建并填写 `.env.docker`

```bash
cp .env.docker.example .env.docker
chmod 600 .env.docker
nano .env.docker
```

重点修改以下几项（其余保持默认即可；若密码或密钥里包含 `$` 符号，请用单引号 `'...'` 包起来）：

```dotenv
# 1) 复用宿主机已有业务 MySQL：必须留空，这样不会启动容器版 MySQL
COMPOSE_PROFILES=

# 2) 对外访问端口与浏览器实际访问地址（影响手册溯源链接）
HTTP_PORT=8080
PUBLIC_API_BASE_URL=http://你的服务器IP:8080
CORS_ORIGINS=[]

# 3) 业务库连接（指向宿主机 MySQL；可用 host.docker.internal 或服务器内网 IP）
APP_DATABASE_URL=mysql+aiomysql://用户名:密码@host.docker.internal:3306/业务库名?charset=utf8mb4

# 4) 鉴权与大模型（直接沿用 Windows backend/.env 中的值）
JWT_SECRET_KEY=沿用原密钥（至少32位）
LLM_API_KEY=你的模型API_Key
LLM_BASE_URL=https://api.deepseek.com
LLM_DEFAULT_MODEL=deepseek-chat

# 5) 只读工业遥测库（直接沿用 Windows backend/.env 中的值）
TELEMETRY_MYSQL_HOST=遥测库IP
TELEMETRY_MYSQL_PORT=3306
TELEMETRY_MYSQL_DATABASE=dcma
TELEMETRY_MYSQL_USERNAME=只读账号
TELEMETRY_MYSQL_PASSWORD=只读密码

# 6) 如需启用本地 CPU 语音唤醒 + SenseVoice 转写，改为以下值：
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

> 如果暂时不用本地语音，把 `INSTALL_LOCAL_VOICE=false`、`VOICE_KWS_PROVIDER=off`、`VOICE_ASR_PROVIDER=openai`（填入 `VOICE_API_KEY`）即可，镜像体积更小、构建更快。

### 第 3 步：构建镜像

先校验配置无误，确认只包含 `backend` 和 `frontend` 两个服务（没有 `mysql`），再构建镜像：

```bash
docker compose --env-file .env.docker config --services
docker compose --env-file .env.docker build
```

> 首次构建会拉取 Python/Node/Nginx 基础镜像并安装依赖（开启 `INSTALL_LOCAL_VOICE=true` 时会额外安装 `sherpa-onnx`），通常需要几分钟。

如果前端在 `RUN npm ci` 下载依赖时出现 `registry.npmjs.org` 连接超时，可在 `.env.docker` 中设置构建机可访问的 npm 源，例如 `NPM_REGISTRY=https://registry.npmmirror.com/`，再运行 `docker compose --env-file .env.docker build`。已下载的包可从 BuildKit 缓存复用。

### 第 4 步：把运行期数据导入 Docker 存储卷

在服务器上建一个临时中转目录 `~/tuagent-data/`，把第 2 节里需要的目录传到对应位置：

```text
~/tuagent-data/
├── manuals/                 # ← 复制自 Windows 的 storage/manuals/
├── baseline/                # ← 可选：内置基线手册与索引
│   ├── g120-cu240be-2-0223-en.pdf
│   └── index/
│       ├── manuals.sqlite3
│       └── manual-vectors.npz
└── voice_models/            # ← 可选：复制自 Windows 的 storage/voice_models/
    ├── kws/
    └── sense-voice/
```

确认文件传完后，执行以下两条命令将其写入 Docker 卷（自动归属容器 UID `10001`，避免权限报错）：

```bash
chmod -R a+rX ~/tuagent-data
docker compose --env-file .env.docker run --rm --no-deps \
  -v ~/tuagent-data:/import:ro \
  --entrypoint sh backend -c "cp -r /import/. /app/storage/"
```

导入完成后即可删除临时目录 `rm -rf ~/tuagent-data`。

> 如果你没有从 Windows 传 `voice_models/`，只想在服务器上直接下载语音模型，运行这一条即可：
> ```bash
> docker compose --env-file .env.docker run --rm --no-deps \
>   --entrypoint python backend scripts/setup_local_voice.py
> ```

### 第 5 步：正式启动并验证

1. 确认已先做好业务库备份，并**停止 Windows 上正在运行的旧后端**。
2. 在 Linux 上启动服务并检查健康状态：

```bash
docker compose --env-file .env.docker up -d --wait
docker compose --env-file .env.docker ps
curl -fsS http://127.0.0.1:8080/api/v1/health
```

看到 `backend` 和 `frontend` 都是 `healthy` 且健康接口返回正常后，打开浏览器访问 `http://你的服务器IP:8080`，用原管理员账号登录验证历史会话、已上传 PDF 预览和诊断功能即可。

---

## 4. 场景 B：全新服务器部署（使用 Docker 自带 MySQL）

如果目标服务器上**还没有**业务 MySQL，只需在上面流程的基础上改动 3 处：

1. **`.env.docker` 中启用内置 MySQL**：
   ```dotenv
   COMPOSE_PROFILES=mysql
   MYSQL_ROOT_PASSWORD=随机强密码1
   MYSQL_PASSWORD=随机强密码2
   APP_DATABASE_URL=mysql+aiomysql://tuagent_app:随机强密码2@mysql:3306/tuagent_app?charset=utf8mb4
   JWT_SECRET_KEY=用 openssl rand -hex 32 生成的随机密钥
   ```
   （`APP_DATABASE_URL` 里的主机名保持为 `mysql`，密码若含特殊字符需 URL 百分号编码。）
2. **跳过旧手册迁移**：若不需要恢复历史数据，第 4 步只按需导入 `baseline/` 或下载 `voice_models/` 即可。
3. **首次启动后创建管理员账号**：
   ```bash
   docker compose --env-file .env.docker exec backend \
     python -m app.cli seed-admin --username admin --email admin@example.com --password "你的强密码"
   ```

---

## 5. 关键配置参数速查

`.env.docker` 仅用于 Compose 注入环境变量，不会被打包进镜像，且已被 `.gitignore` 忽略。

| 分组 | 变量名 | 说明 |
|---|---|---|
| **数据库** | `COMPOSE_PROFILES` | `mysql` = 启动容器内 MySQL；**留空** = 连接已有外部 MySQL |
| | `APP_DATABASE_URL` | 业务库异步连接串（`mysql+aiomysql://...`），严禁指向 `dcma` |
| | `TELEMETRY_MYSQL_*` | 外部 `dcma` 遥测库连接（账号只授予 `SELECT` 权限） |
| **网络与鉴权** | `HTTP_PORT` | 宿主机对外端口，默认 `8080` |
| | `PUBLIC_API_BASE_URL` | 浏览器实际访问的地址（如 `http://10.108.13.250:8080` 或域名） |
| | `CORS_ORIGINS` | 同源部署保持 `[]`；跨域时写 JSON 数组，禁止通配符 `*` |
| | `JWT_SECRET_KEY` | 至少 32 字符随机密钥 |
| **模型与向量** | `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_DEFAULT_MODEL` | 大模型服务配置；未填 Key 时诊断返回 `503 MODEL_UNAVAILABLE` |
| | `OLLAMA_BASE_URL` / `EMBEDDING_MODEL` | 可选向量服务；留空时自动使用规则检索 |
| **语音** | `INSTALL_LOCAL_VOICE` | 镜像构建参数：`true` 安装 CPU 版 `sherpa-onnx`；修改后需重新 `build` |
| | `VOICE_KWS_PROVIDER` / `VOICE_ASR_PROVIDER` | 本地填 `local_sherpa`，云端 ASR 填 `openai`（唤醒填 `off`） |
| | `VOICE_LOCAL_*` | 容器内模型路径，固定位于 `/app/storage/voice_models/...` |

---

## 6. 常用运维命令与排障

### 内网 HTTPS 与 Windows 麦克风

Linux 上可用 Compose 的 `!override` 端口覆盖为前端 Nginx 启用 TLS。以下为本机部署参数。服务器证书的 SAN 包含内网 IP，证书目录位于仓库外，容器只读挂载站点证书和站点私钥。若已有单位内部 CA，可使用它签发的证书链。

```dotenv
COMPOSE_FILE=docker-compose.yml:deploy/compose.https.yml
TUAGENT_LAN_IP=10.108.13.250
HTTPS_PORT=8443
TUAGENT_TLS_DIR=/home/lenovo/.config/tuagent/pki/server
PUBLIC_API_BASE_URL=https://10.108.13.250:8443
```

在项目根目录运行 `docker compose --env-file .env.docker up -d --wait`。该配置只将前端 HTTPS 发布到指定内网地址，容器内的 HTTP 用于健康检查。启用本地唤醒和转写还需设置 `INSTALL_LOCAL_VOICE=true` 并构建后端镜像。

首次访问时，在 Windows PowerShell 用已有 SSH 连接下载公开的根证书，核对管理员提供的 SHA-256 指纹后，将证书安装到当前用户的受信任根证书存储。

```powershell
scp lenovo@10.108.13.250:/home/lenovo/.config/tuagent/pki/TuAgent-LAN-Root.cer .
Get-FileHash .\TuAgent-LAN-Root.cer -Algorithm SHA256
Import-Certificate -FilePath .\TuAgent-LAN-Root.cer -CertStoreLocation Cert:\CurrentUser\Root
```

在 Edge 或 Chrome 中访问 `https://10.108.13.250:8443` 并允许本站使用麦克风。新地址需要重新登录。换用其他设备时也需安装根证书，可由单位 IT 统一分发。

本机站点证书于 2027-12-09 到期。续期时可用同一 CA 签发含相同 IP SAN 的站点证书，核验新证书后替换 `server/server.crt`；轮换站点密钥时同时替换对应的 `server/server.key`。执行以下命令加载新证书，并从服务器验证浏览器使用的入口：

```bash
docker compose --env-file .env.docker exec frontend nginx -t &&
  docker compose --env-file .env.docker exec frontend nginx -s reload
curl --cacert ~/.config/tuagent/pki/authority/ca.crt https://10.108.13.250:8443/api/v1/health
```

根签名密钥在 `~/.config/tuagent/pki/authority/`，由运维人员单独保管和备份。客户端只领取公开的 `.cer` 文件。

### 日常运维

```bash
# 查看容器状态与实时日志
docker compose --env-file .env.docker ps
docker compose --env-file .env.docker logs -f --tail=100 backend

# 拉取新代码后重新构建并滚动重启
git pull
docker compose --env-file .env.docker up -d --build --wait

# 查看当前数据库迁移版本 / 检查 Nginx 配置
docker compose --env-file .env.docker exec backend alembic current
docker compose --env-file .env.docker exec frontend nginx -t

# 停止服务（保留数据卷，安全）
docker compose --env-file .env.docker down
```

> **切勿随意执行 `docker compose down -v`**！`-v` 会删除 `tuagent_storage` 和 `tuagent_mysql` 命名卷中的所有持久化文件。备份时请同时备份业务 MySQL 与 `tuagent_storage` 卷。

### 常见排障

1. **后端一直打印 `Waiting for business database...` 或报 `Access denied`**（同机外部 MySQL 常见）：
   - **检查 MySQL 监听**：确认宿主机 MySQL 配置 `bind-address = 0.0.0.0`（不是只监听 `127.0.0.1`）。
   - **检查 MySQL 账号授权**：Docker 容器连宿主机时来源 IP 通常是 `172.17.x.x` / `172.18.x.x`，确保数据库用户允许该网段或 `%` 登录（如 `'tuagent'@'%'`）。
   - **检查 Linux 防火墙**：如开启了 `ufw` / `firewalld`，需放行 Docker 网段访问 `3306` 端口（例如 `sudo ufw allow from 172.16.0.0/12 to any port 3306`）。
2. **内网用 `http://服务器IP:8080` 打开页面，浏览器无法开启麦克风语音**：
   - 这是浏览器安全限制：非本机地址调用麦克风必须走 **HTTPS**。
   - **生产用法**：按上面的「内网 HTTPS 与 Windows 麦克风」配置受信任的入口。若由已有网关终止 TLS，请转发 `/api/v1/voice/wake/ws` 的 WebSocket `Upgrade` 头，且关闭 `/api/` 缓冲。
   - **临时测试用法**：在自己电脑执行 SSH 端口转发：
     ```powershell
     ssh -L 18080:127.0.0.1:8080 user@你的服务器IP
     ```
     然后在浏览器打开 `http://localhost:18080` 即可直接调用麦克风（此时可将 `.env.docker` 中 `PUBLIC_API_BASE_URL` 临时设为 `http://localhost:18080`）。
3. **数据库版本回滚**：
   - 先停流量并备份数据库，再执行 `docker compose --env-file .env.docker run --rm --entrypoint alembic backend downgrade <目标修订号>`。不要回滚到 `base`（会删表），也不要靠删除数据卷来回滚。

---

## 7. 代理特性、配置核验与验收边界

- **Nginx 代理配置**（`deploy/nginx.conf`）：`/api/` 关闭响应缓冲与缓存（支持 SSE 逐帧流式与 600s 超时）、透传 `Range`/`If-Range`（支持 PDF 分片预览）、上传上限 `110 MiB`（匹配后端 `100 MiB` 限额）、支持 `/api/v1/voice/wake/ws` WebSocket 转发，并配置 SPA 深链回退与安全响应头。
- **启动入口**（`deploy/start_backend.py`）：启动时最多等待业务库 90 秒，自动执行 `alembic upgrade head` 成功后以 `exec` 拉起单 worker Uvicorn；停止时 `stop_grace_period: 120s` 等待在途诊断和建库任务结算。
- **离线配置静态核验**（开发机无 Docker 时运行）：
  ```powershell
  backend/.venv/Scripts/python.exe -m pip install -r deploy/requirements-validation.txt
  backend/.venv/Scripts/python.exe deploy/validate_config.py
  ```
- **真实全栈验收脚本**（基于本机 `backend/.env`，会创建临时账号并真实调用已配置模型，结束后自动清理）：
  ```powershell
  backend/.venv/Scripts/python.exe deploy/live_acceptance.py --run
  ```
- **Docker 主机实测检查项**：在 Linux Docker 主机首次上线后，应验证 `config --quiet`、`nginx -t`、`/api/v1/health`、SPA 深链刷新、真实 SSE 流式输出与中止、大 PDF 上传与 Range 预览、语音唤醒转写及容器重启后数据持久性。

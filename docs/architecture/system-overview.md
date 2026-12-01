# 系统全景架构蓝图（System Overview）

## 1. 全栈架构全景图

```mermaid
flowchart TB
    subgraph Client["前端工作台 (React + TypeScript + Vite)"]
        UI_Auth["登录 / 权限路由守卫"]
        UI_Chat["三栏诊断工作台\n会话流 / Tool 卡片 / 中止按钮"]
        UI_Evidence["右侧证据面板\nDiagnosisRecord 卡 / ECharts 波形 / PDF 页码 / Trace"]
        UI_Manual["PDF 手册管理页\n拖拽上传 / 异步建库进度"]
    end

    Nginx["Nginx 反向代理\n静态托管 + /api 转发 (SSE proxy_buffering off)"]

    subgraph Backend["应用后端 (FastAPI + SQLAlchemy Async)"]
        API_Auth["Auth & RBAC\nJWT Access/Refresh"]
        API_Chat["Session & Run API\nSSE Bridge + ActiveRunRegistry"]
        API_Tel["Telemetry直连 API\n波形降采样 / 健康概览"]
        API_Diag["Diagnosis & Trace API\n工单归档 / Markdown导出"]
        API_Manual["Manual API\nPDF上传 / 鉴权预览 / 异步Job"]
        Worker["Async Manual Pipeline\n解析 -> SQLite索引 -> 向量化"]
    end

    subgraph Core["核心引擎 SDK (src/tuagent/) — 零 Web 耦合"]
        Agent["Agent + _RunLoop\nRunEvent 流 / abort() / continue_run()"]
        Tools["9 只读与核验工具 + 4 Skills"]
        ManualSDK["tuagent.manual\nimporter / index / vectors"]
        TelSDK["tuagent.telemetry\n只读遥测查询"]
    end

    subgraph Storage["双数据源与文件存储"]
        AppDB[("MySQL 业务读写库\ntuagent_app")]
        TelDB[("MySQL 工业遥测只读库\ndcma")]
        FS[("隔离文件存储 storage/\nglobal/ 与 users/{user_id}/")]
        LLM["LLM Provider\nOpenAI Compatible API"]
    end

    Client --> Nginx --> Backend
    API_Auth --> AppDB
    API_Chat --> AppDB
    API_Chat --> Agent
    API_Diag --> AppDB
    API_Tel --> TelSDK --> TelDB
    API_Manual --> AppDB
    API_Manual --> FS
    API_Manual --> Worker --> ManualSDK
    Worker --> FS
    Agent --> Tools
    Agent --> LLM
    Tools --> TelDB
    Tools --> FS
```

---

## 2. SSE 流式运行与中止时序

```mermaid
sequenceDiagram
    participant FE as React 前端
    participant API as FastAPI SSE 端点
    participant Reg as ActiveRunRegistry
    participant AG as tuagent.Agent

    FE->>API: POST /api/sessions/{id}/runs (Bearer JWT, prompt)
    API->>API: 校验 session.user_id == current_user.id & 获取会话并发锁
    API->>AG: 构造 Agent(history=DB历史, index_dir=用户可用索引)
    API->>Reg: 注册 active_runs[run_id] = (agent, user_id)
    API-->>FE: HTTP 200 (text/event-stream) + event: run_start

    par 后台执行 Agent.run
        AG->>API: on_event(RunEvent) -> asyncio.Queue.put_nowait()
        API-->>FE: event: turn_start / tool_start / tool_end / text_delta
    and 用户点击“停止生成”（可选）
        FE->>API: POST /api/runs/{run_id}/abort
        API->>Reg: 校验 user_id 后调用 agent.abort()
        AG->>AG: 结算已发起工具批次，返回 status="cancelled"
    end

    AG-->>API: RunResult + TraceRecorder 汇总 + DiagnosisRecord
    API->>API: 事务落盘新增 messages、run_traces、diagnosis_records
    API-->>FE: event: diagnosis_record (若有) + event: run_end
    API->>Reg: 移除 active_runs[run_id] 并释放会话锁
```

---

## 3. 目标目录规范

### 3.1 后端目录（`backend/`）
```text
backend/
├── pyproject.toml              # 后端独立依赖（fastapi, uvicorn, sqlalchemy, aiomysql, alembic, pyjwt, pwdlib/passlib 等）
├── alembic.ini
├── alembic/
│   └── versions/               # 数据库迁移脚本
├── app/
│   ├── main.py                 # FastAPI 应用入口、lifespan、CORS、全局异常处理
│   ├── core/
│   │   ├── config.py           # Pydantic Settings（读写库、遥测库、JWT、存储目录、LLM 配置）
│   │   ├── security.py         # 密码哈希、JWT 签发与校验
│   │   ├── database.py         # AsyncEngine / AsyncSession 工厂
│   │   └── deps.py             # FastAPI 依赖注入（get_db, get_current_user, require_admin）
│   ├── models/                 # SQLAlchemy 2.0 ORM 模型（对应 database-schema.md）
│   ├── schemas/                # 请求/响应 Pydantic 模型与统一错误码
│   ├── services/
│   │   ├── auth_service.py     # 注册、登录、Token 刷新与吊销
│   │   ├── session_service.py  # 会话 CRUD、DB <-> tuagent.Message 映射与防越权校验
│   │   ├── runtime_service.py  # SSE 桥接、ActiveRunRegistry、会话锁、abort/continue
│   │   ├── telemetry_service.py# 遥测设备/曲线降采样/健康概览直连封装
│   │   ├── diagnosis_service.py# 诊断记录提取、归档检索、Markdown 导出
│   │   └── manual_service.py   # PDF 上传校验、隔离存储、异步导入与向量化流水线
│   └── api/
│       └── v1/
│           ├── router.py
│           ├── auth.py
│           ├── users.py
│           ├── sessions.py
│           ├── runs.py
│           ├── telemetry.py
│           ├── diagnoses.py
│           ├── manuals.py
│           └── traces.py
└── tests/                      # 后端 pytest 集成测试（鉴权、防越权、SSE、PDF 上传）
```

### 3.2 前端目录（`frontend/`）
```text
frontend/
├── package.json
├── vite.config.ts
├── tailwind.config.ts
├── src/
│   ├── main.tsx
│   ├── app/                    # 路由、全局 Provider、AuthGuard
│   ├── api/                    # HTTP 客户端（自动带 JWT & 刷新）、SSE 流式解析器、类型定义
│   ├── stores/                 # 状态管理（Zustand：authStore, workspaceStore）
│   ├── components/
│   │   ├── layout/             # 顶部栏、侧边导航、三栏容器
│   │   ├── chat/               # 消息气泡、Markdown 渲染、ToolCallCard、输入框与中止按钮
│   │   ├── evidence/           # DiagnosisRecordCard、TelemetryChart(ECharts)、PdfPreviewModal、TraceWaterfall
│   │   └── manuals/            # PDF 上传弹窗、建库任务状态徽章
│   └── pages/
│       ├── LoginPage.tsx
│       ├── WorkspacePage.tsx   # 核心三栏诊断工作台
│       ├── ManualsPage.tsx     # PDF 知识库管理页
│       ├── ReportsPage.tsx     # 历史诊断报告库页
│       └── AdminPage.tsx       # 管理员概览（用户管理、全局 Trace/Token 统计）
```

---

## 4. 部署拓扑与关键配置注意事项

1. **Nginx SSE 代理**：在 `deploy/nginx.conf` 中针对 `/api/`（尤其是 `/runs` 路径）必须配置：
   ```nginx
   proxy_http_version 1.1;
   proxy_set_header Connection "";
   proxy_buffering off;
   proxy_cache off;
   chunked_transfer_encoding on;
   proxy_read_timeout 600s;
   ```
   否则 Nginx 会缓冲 SSE 分片导致前端无法实时流式输出。
2. **文件存储持久化**：Docker Compose 使用命名卷 `tuagent_storage:/app/storage` 保存 PDF 原件与 SQLite/向量索引，`tuagent_mysql` 保存业务数据库。本地 `storage/` 已被 Git 和 Docker 构建上下文忽略。
3. **环境变量隔离**：后端从 `backend/.env` 读取 `APP_DATABASE_URL`、`TELEMETRY_MYSQL_*`、`JWT_SECRET_KEY`、`LLM_API_KEY`；Compose 通过 `.env.docker` 插值传入，仅提交 `.env.docker.example` 等模板。`TUAGENT_API_KEY` 属于独立 CLI 配置，不是后端的模型密钥字段。
4. **单实例与迁移**：容器以非 root 用户、单 ASGI worker 运行，启动前等待业务库并执行 `alembic upgrade head`。自托管 MySQL 使用 `mysql` profile，可通过配置改为外部业务库；遥测库始终外置只读。详细命令和本次 Docker 环境限制见 [部署说明](deployment.md)。

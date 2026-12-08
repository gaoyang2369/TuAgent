# 数据库表结构设计（Database Schema）

## 1. 设计原则

1. **双库物理/逻辑隔离**：
   - 工业遥测库（`dcma`，只读）：继续由 `src/tuagent/telemetry/` 访问，**不在该库中创建任何应用表**。
   - 应用业务库（`tuagent_app`，MySQL 8.0+，`utf8mb4_unicode_ci`）：存放 Web 平台所有业务表，由 `backend/alembic/` 统一管理迁移。
2. **多用户隔离约束**：
   - 所有用户私有资源表（`sessions`、`diagnosis_records`、`run_traces`、`manuals`、`manual_jobs`）均显式携带 `user_id`（或 `owner_id`）并建立联合索引 `(user_id, created_at)`。
   - Service 层任何单记录查询均使用 `WHERE id = :id AND user_id = :current_user_id`（全局共享手册除外），杜绝 IDOR 水平越权。
3. **主键策略**：外部暴露的业务实体统一采用 **UUIDv4 / ULID 字符串（`CHAR(36)`）** 作为主键，避免自增整数 ID 暴露业务量或被遍历猜解；高频明细表（`messages`）使用 `BIGINT UNSIGNED` 自增主键配合 `(session_id, seq_no)` 保证严格消息顺序。
4. **时间字段**：统一使用 `DATETIME(3)` 存储 UTC 时间，前端按用户时区（默认北京时间 UTC+8）渲染；工业遥测事件时间戳仍沿用毫秒时间戳与 `time_beijing`。

---

## 2. 实体关系图（ER Diagram）

```mermaid
erDiagram
    users ||--o{ refresh_tokens : has
    users ||--o{ sessions : owns
    users ||--o{ manuals : uploads
    users ||--o{ manual_jobs : triggers
    users ||--o{ diagnosis_records : owns
    users ||--o{ run_traces : owns

    sessions ||--o{ messages : contains
    sessions ||--o{ run_traces : records
    sessions ||--o{ diagnosis_records : produces
    run_traces ||--o{ diagnosis_records : yields

    manuals ||--o{ manual_jobs : builds
```

---

## 3. 核心表完整 DDL（MySQL 8.0+）

### 3.1 `users` — 用户与角色表
```sql
CREATE TABLE users (
    id              CHAR(36)     NOT NULL COMMENT '用户 UUID',
    username        VARCHAR(64)  NOT NULL COMMENT '登录用户名（唯一）',
    email           VARCHAR(128) NOT NULL COMMENT '邮箱（唯一）',
    display_name    VARCHAR(64)  NOT NULL COMMENT '展示名称',
    password_hash   VARCHAR(255) NOT NULL COMMENT 'Argon2/bcrypt 密码哈希',
    role            ENUM('guest', 'engineer', 'admin') NOT NULL DEFAULT 'guest' COMMENT 'RBAC 角色',
    is_active       TINYINT(1)   NOT NULL DEFAULT 1 COMMENT '账号是否启用',
    last_login_at   DATETIME(3)  NULL COMMENT '最近登录时间 (UTC)',
    created_at      DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at      DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_users_username (username),
    UNIQUE KEY uk_users_email (email),
    KEY idx_users_role_active (role, is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='平台用户表';
```

### 3.2 `refresh_tokens` — 刷新令牌表（支持主动登出与吊销）
```sql
CREATE TABLE refresh_tokens (
    id              CHAR(36)     NOT NULL COMMENT 'Token 记录 UUID',
    user_id         CHAR(36)     NOT NULL COMMENT '所属用户 ID',
    token_hash      CHAR(64)     NOT NULL COMMENT 'Refresh Token SHA-256 哈希（不存明文）',
    user_agent      VARCHAR(255) NULL COMMENT '客户端 UA',
    ip_address      VARCHAR(64)  NULL COMMENT '登录 IP',
    expires_at      DATETIME(3)  NOT NULL COMMENT '过期时间 (UTC)',
    revoked_at      DATETIME(3)  NULL COMMENT '吊销时间，NULL 表示有效',
    created_at      DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_refresh_tokens_hash (token_hash),
    KEY idx_refresh_tokens_user_exp (user_id, expires_at),
    CONSTRAINT fk_refresh_tokens_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Refresh Token 吊销与会话管理表';
```

### 3.3 `sessions` — 诊断会话表
```sql
CREATE TABLE sessions (
    id                  CHAR(36)     NOT NULL COMMENT '会话 UUID',
    user_id             CHAR(36)     NOT NULL COMMENT '归属用户 ID（强隔离字段）',
    title               VARCHAR(160) NOT NULL DEFAULT '新诊断会话' COMMENT '会话标题',
    default_source      VARCHAR(64)  NULL COMMENT '默认遥测表名（如 sim_f30002_overvoltage）',
    default_window_mode ENUM('last_seconds', 'range', 'none') NOT NULL DEFAULT 'last_seconds' COMMENT '默认时间窗模式',
    default_last_seconds INT UNSIGNED NULL DEFAULT 3600 COMMENT '相对窗口秒数',
    default_start_ms    BIGINT UNSIGNED NULL COMMENT '固定窗口起始 Epoch 毫秒',
    default_end_ms      BIGINT UNSIGNED NULL COMMENT '固定窗口结束 Epoch 毫秒',
    manual_scope        ENUM('global', 'private', 'all') NOT NULL DEFAULT 'all' COMMENT '检索手册范围',
    model_name          VARCHAR(64)  NULL COMMENT '指定模型覆盖，NULL 使用系统默认',
    message_count       INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '消息总数快照',
    total_tokens        INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '累计 Token 消耗',
    is_archived         TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否归档/软删除',
    last_message_at     DATETIME(3)  NULL COMMENT '最近活跃时间',
    created_at          DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at          DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_sessions_user_active (user_id, is_archived, updated_at DESC),
    CONSTRAINT fk_sessions_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='用户诊断会话表';
```

### 3.4 `messages` — 会话消息明细表（与 `tuagent.messages` 无损互转）
```sql
CREATE TABLE messages (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '自增消息 ID',
    session_id      CHAR(36)        NOT NULL COMMENT '所属会话 ID',
    run_id          CHAR(36)        NULL COMMENT '产生该消息的 Run ID（user 消息可绑定触发的 run_id）',
    seq_no          INT UNSIGNED    NOT NULL COMMENT '会话内严格递增序号（从 1 开始）',
    role            ENUM('user', 'assistant', 'tool_result') NOT NULL COMMENT '对应 UserMessage / AssistantMessage / ToolResultMessage',
    content         MEDIUMTEXT      NOT NULL COMMENT '消息文本内容',
    tool_calls_json JSON            NULL COMMENT 'AssistantMessage.tool_calls: [{id, name, arguments}]',
    tool_call_id    VARCHAR(128)    NULL COMMENT 'ToolResultMessage.tool_call_id',
    tool_name       VARCHAR(64)     NULL COMMENT '冗余工具名，便于前端渲染与统计',
    is_error        TINYINT(1)      NOT NULL DEFAULT 0 COMMENT 'ToolResultMessage.is_error',
    error_code      VARCHAR(64)     NULL COMMENT 'ToolResultMessage.error_code',
    details_json    JSON            NULL COMMENT 'ToolResultMessage.details（含结构化证据回执）',
    created_at      DATETIME(3)     NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    UNIQUE KEY uk_messages_session_seq (session_id, seq_no),
    KEY idx_messages_session_run (session_id, run_id),
    CONSTRAINT fk_messages_session FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='会话完整消息历史表';
```

> **无损映射保障**：`messages` 表的字段与 [session.py](file:///d:/Project/Idea/TuAgent/src/tuagent/session.py) 中 `_record()`/`_message()` 的结构完全对齐，加载会话时按 `seq_no ASC` 读取即可直接通过 `tuagent.messages._validate_history()` 校验并注入 `Agent(history=...)`。

### 3.5 `run_traces` — Agent 运行轨迹与 Token 统计表
```sql
CREATE TABLE run_traces (
    run_id              CHAR(36)     NOT NULL COMMENT '与 RunEvent.run_id 一致',
    session_id          CHAR(36)     NOT NULL COMMENT '所属会话 ID',
    user_id             CHAR(36)     NOT NULL COMMENT '归属用户 ID',
    model_name          VARCHAR(64)  NOT NULL COMMENT '实际调用的模型名称',
    status              ENUM('running', 'completed', 'failed', 'turn_limit', 'cancelled', 'incomplete')
                                     NOT NULL DEFAULT 'running' COMMENT '与 RunStatus 一致 + running',
    error_code          VARCHAR(64)  NULL COMMENT '失败或中止错误码',
    turns_count         INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '总轮次',
    tool_calls_count    INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '工具调用总次数',
    duration_ms         DOUBLE       NOT NULL DEFAULT 0 COMMENT '总耗时 (ms)',
    input_tokens        INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '输入 Token 数',
    output_tokens       INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '输出 Token 数',
    total_tokens        INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '总 Token 数',
    spans_json          JSON         NULL COMMENT 'TraceRecorder 输出的 turns/tools 耗时明细（含 tool_interval 相对偏移）',
    started_at          DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    finished_at         DATETIME(3)  NULL,
    idempotency_key     VARCHAR(128) COLLATE utf8mb4_bin NULL,
    request_fingerprint CHAR(64)     NULL,
    last_checkpoint_at  DATETIME(3)  NULL,
    heartbeat_at        DATETIME(3)  NULL,
    worker_id           VARCHAR(64)  NULL,
    estimated_cost_usd  DECIMAL(12,6) NOT NULL DEFAULT 0,
    request_id          VARCHAR(64)  NULL,
    trace_id            VARCHAR(64)  NULL,
    PRIMARY KEY (run_id),
    UNIQUE KEY uk_traces_user_session_idem (user_id, session_id, idempotency_key),
    KEY idx_traces_status_heartbeat (status, heartbeat_at),
    KEY idx_traces_user_time (user_id, started_at DESC),
    KEY idx_traces_session_time (session_id, started_at DESC),
    KEY idx_traces_status (status),
    CONSTRAINT fk_traces_session FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE,
    CONSTRAINT fk_traces_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='Agent 运行 Trace 与用量表';
```

业务库迁移 `0004_observability_trace_ids` 从 `0003` 升级，仅追加两个可空关联字段。历史记录保持 NULL。新运行保存实际请求 ID 和可选 W3C Trace ID。降级至 `0003` 移除两列并保留运行、检查点和费用数据。已脱敏的模型往返正文按保留期存放在受限文件目录。

### 3.6 `diagnosis_records` — 结构化诊断记录归档表
```sql
CREATE TABLE diagnosis_records (
    id                      CHAR(36)     NOT NULL COMMENT '诊断记录 UUID',
    user_id                 CHAR(36)     NOT NULL COMMENT '归属用户 ID（强隔离）',
    session_id              CHAR(36)     NOT NULL COMMENT '关联会话 ID',
    run_id                  CHAR(36)     NOT NULL COMMENT '产出该记录的 Run ID',
    subject_type            ENUM('fault', 'alarm', 'anomaly', 'normal', 'insufficient_evidence')
                                         NOT NULL COMMENT '对应 DiagnosisRecord.subject_type',
    title                   VARCHAR(200) NOT NULL COMMENT '诊断标题',
    summary                 TEXT         NOT NULL COMMENT '诊断结论摘要',
    table_name              VARCHAR(64)  NOT NULL COMMENT '遥测设备源表名',
    profile_version         VARCHAR(64)  NOT NULL COMMENT '字段配置版本',
    primary_code            VARCHAR(16)  NULL COMMENT '主故障/报警码（如 F30002），便于检索筛选',
    requested_range_beijing VARCHAR(128) NOT NULL COMMENT '请求时间窗（北京时间描述）',
    coverage_summary        VARCHAR(255) NOT NULL COMMENT '覆盖与数据缺口摘要',
    record_json             JSON         NOT NULL COMMENT '完整校验通过的 DiagnosisRecord JSON（events/telemetry_claims/manual_causes/pending_checks/limitations）',
    markdown_report         MEDIUMTEXT   NULL COMMENT '最终渲染或生成的中文 Markdown 诊断报告',
    created_at              DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    source_tool_call_id     VARCHAR(128) COLLATE utf8mb4_bin NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uk_diag_run_tool_call (run_id, source_tool_call_id),
    KEY idx_diag_user_time (user_id, created_at DESC),
    KEY idx_diag_user_source_code (user_id, table_name, primary_code),
    KEY idx_diag_session (session_id),
    CONSTRAINT fk_diag_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_diag_session FOREIGN KEY (session_id) REFERENCES sessions (id) ON DELETE CASCADE,
    CONSTRAINT fk_diag_run FOREIGN KEY (run_id) REFERENCES run_traces (run_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='核验通过的结构化故障诊断归档表';
```

迁移 `0002_checkpoint_and_idempotency` 在业务库追加以上六个可空字段与三个索引。旧记录保留 NULL。每轮在同一事务中追加配对消息、更新会话计数与用量差额、保存已接受的归档及 Trace 快照。`last_checkpoint_at` 记录最近完成轮的提交时间，`heartbeat_at` 在运行开始、检查点和正常结算时更新。`worker_id` 标识创建运行的单实例 Worker。启动对账保留已提交的消息、归档和用量。

### 3.7 `manuals` — 设备 PDF 手册元数据表
```sql
CREATE TABLE manuals (
    id                  CHAR(36)     NOT NULL COMMENT '手册 UUID',
    owner_id            CHAR(36)     NOT NULL COMMENT '上传者用户 ID',
    scope               ENUM('global', 'private') NOT NULL DEFAULT 'private' COMMENT 'global 仅 admin 可建，全体可读；private 仅 owner 可见',
    file_name           VARCHAR(255) NOT NULL COMMENT '原始上传文件名',
    file_size_bytes     BIGINT UNSIGNED NOT NULL COMMENT 'PDF 文件大小',
    sha256              CHAR(64)     NOT NULL COMMENT 'PDF 内容 SHA-256（同 scope/owner 下防重复上传）',
    storage_rel_path    VARCHAR(512) NOT NULL COMMENT '相对 storage 根目录的安全路径（禁止前端直接拼接）',
    document_number     VARCHAR(80)  NOT NULL COMMENT 'ManualEdition.document_number（如 A5E03379753）',
    edition             VARCHAR(80)  NOT NULL COMMENT 'ManualEdition.edition（如 04/2018）',
    language            VARCHAR(32)  NOT NULL DEFAULT 'en' COMMENT 'ManualEdition.language',
    device_series       VARCHAR(80)  NOT NULL COMMENT 'ManualEdition.device_series（如 G120_SIM）',
    control_units_json  JSON         NOT NULL COMMENT 'ManualEdition.control_units 字符串数组',
    firmware_versions_json JSON      NOT NULL COMMENT 'ManualEdition.firmware_versions 字符串数组',
    page_start          INT UNSIGNED NULL COMMENT '用户指定起始页（可空，由书签自动探测）',
    page_end            INT UNSIGNED NULL COMMENT '用户指定结束页',
    indexed_entries_count INT UNSIGNED NOT NULL DEFAULT 0 COMMENT '成功解析的故障/报警条目数',
    has_vectors         TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否已构建向量索引',
    status              ENUM('pending', 'indexing', 'ready', 'failed') NOT NULL DEFAULT 'pending' COMMENT '当前可用状态',
    error_message       TEXT         NULL COMMENT '最近一次导入/向量化失败原因',
    created_at          DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    updated_at          DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_manuals_scope_owner (scope, owner_id, created_at DESC),
    KEY idx_manuals_doc_series (document_number, device_series),
    KEY idx_manuals_sha256 (sha256),
    CONSTRAINT fk_manuals_owner FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='设备 PDF 手册与索引元数据表';
```

### 3.8 `manual_jobs` — PDF 异步解析与向量化任务表
```sql
CREATE TABLE manual_jobs (
    id              CHAR(36)     NOT NULL COMMENT '任务 UUID',
    manual_id       CHAR(36)     NOT NULL COMMENT '关联手册 ID',
    user_id         CHAR(36)     NOT NULL COMMENT '触发用户 ID',
    job_type        ENUM('import_and_embed', 'rebuild_vectors', 'delete_from_index')
                                 NOT NULL DEFAULT 'import_and_embed',
    status          ENUM('pending', 'parsing', 'indexing', 'embedding', 'succeeded', 'failed')
                                 NOT NULL DEFAULT 'pending' COMMENT '任务状态机',
    progress_pct    TINYINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '进度百分比 0..100',
    log_summary     TEXT         NULL COMMENT '关键日志或统计 JSON（解析页码范围、条目数、耗时）',
    error_message   TEXT         NULL COMMENT '失败堆栈摘要（如 ManualImportError 原因）',
    started_at      DATETIME(3)  NULL,
    finished_at     DATETIME(3)  NULL,
    created_at      DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_manual_jobs_manual (manual_id, created_at DESC),
    KEY idx_manual_jobs_user_status (user_id, status),
    CONSTRAINT fk_manual_jobs_manual FOREIGN KEY (manual_id) REFERENCES manuals (id) ON DELETE CASCADE,
    CONSTRAINT fk_manual_jobs_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='PDF 手册异步建库任务状态表';
```

---

## 4. 关键索引与并发一致性说明

- **PDF 索引写入串行化**：同一个 `index_dir`（`global` 目录或某个 `users/{user_id}` 目录）下的 `manuals.sqlite3` 写入由进程内 `asyncio.Lock`（按 `index_dir` 粒度）串行保护，复用 `tuagent.manual.index._publish()` 的原子替换机制，避免并发上传损坏 SQLite 文件。
- **删除手册处理**：删除某份 `manuals` 记录时，同步删除对应 PDF 原件，并触发该 `index_dir` 的索引重建（或移除该 `document_key` 对应的 SQLite 记录及向量缓存），确保已删除手册不会被 Agent 再次召回。

## v5.0 设备分配

修订 `0005` 保留已有角色，工程师初始设备列表为空。分配表的设备与用户组合唯一，删除用户时级联清理分配，删除分配人时将 `assigned_by` 置空。回滚到 `0004` 会移除分配表，并将游客转换为停用的工程师，以避免旧版本恢复登录后扩大权限。表结构见[设备隔离规范](rbac-device-scope-spec.md)。

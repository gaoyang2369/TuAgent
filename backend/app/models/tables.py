from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    JSON,
    Boolean,
    Double,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .base import (
    BIG_UINT,
    MEDIUM_TEXT,
    MYSQL_OPTIONS,
    TINY_UINT,
    UINT,
    UTC_DATETIME,
    Base,
    TimestampDefault,
    new_id,
)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(
        CHAR(36), primary_key=True, default=new_id, comment="用户 UUID"
    )
    username: Mapped[str] = mapped_column(
        String(64).with_variant(String(64, collation="NOCASE"), "sqlite"),
        comment="登录用户名（唯一）",
    )
    email: Mapped[str] = mapped_column(
        String(128).with_variant(String(128, collation="NOCASE"), "sqlite"),
        comment="邮箱（唯一）",
    )
    display_name: Mapped[str] = mapped_column(String(64), comment="展示名称")
    password_hash: Mapped[str] = mapped_column(
        String(255), comment="Argon2/bcrypt 密码哈希"
    )
    role: Mapped[str] = mapped_column(
        Enum("guest", "engineer", "admin", create_constraint=True),
        server_default="guest",
        comment="RBAC 角色",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, server_default="1", comment="账号是否启用"
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        UTC_DATETIME, comment="最近登录时间 (UTC)"
    )
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME,
        server_default=TimestampDefault(on_update=True),
        onupdate=TimestampDefault(),
    )

    __table_args__ = (
        UniqueConstraint("username", name="uk_users_username"),
        UniqueConstraint("email", name="uk_users_email"),
        Index("idx_users_role_active", "role", "is_active"),
        {**MYSQL_OPTIONS, "comment": "平台用户表"},
    )


class UserDeviceAssignment(Base):
    __tablename__ = "user_device_assignments"
    id: Mapped[str] = mapped_column(CHAR(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", name="fk_uda_user", ondelete="CASCADE")
    )
    table_name: Mapped[str] = mapped_column(String(64))
    assigned_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", name="fk_uda_admin", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )
    __table_args__ = (
        UniqueConstraint("user_id", "table_name", name="uk_user_device"),
        Index("idx_user_device_table", "table_name"),
        {**MYSQL_OPTIONS, "comment": "用户负责设备分配表"},
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"
    id: Mapped[str] = mapped_column(
        CHAR(36), primary_key=True, default=new_id, comment="Token 记录 UUID"
    )
    user_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", name="fk_refresh_tokens_user", ondelete="CASCADE"),
        comment="所属用户 ID",
    )
    token_hash: Mapped[str] = mapped_column(
        CHAR(64), comment="Refresh Token SHA-256 哈希（不存明文）"
    )
    user_agent: Mapped[str | None] = mapped_column(String(255), comment="客户端 UA")
    ip_address: Mapped[str | None] = mapped_column(String(64), comment="登录 IP")
    expires_at: Mapped[datetime] = mapped_column(UTC_DATETIME, comment="过期时间 (UTC)")
    revoked_at: Mapped[datetime | None] = mapped_column(
        UTC_DATETIME, comment="吊销时间，NULL 表示有效"
    )
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )

    __table_args__ = (
        UniqueConstraint("token_hash", name="uk_refresh_tokens_hash"),
        Index("idx_refresh_tokens_user_exp", "user_id", "expires_at"),
        {**MYSQL_OPTIONS, "comment": "Refresh Token 吊销与会话管理表"},
    )


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(
        CHAR(36), primary_key=True, default=new_id, comment="会话 UUID"
    )
    user_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", name="fk_sessions_user", ondelete="CASCADE"),
        comment="归属用户 ID（强隔离字段）",
    )
    title: Mapped[str] = mapped_column(
        String(160), server_default="新诊断会话", comment="会话标题"
    )
    default_source: Mapped[str | None] = mapped_column(
        String(64), comment="默认遥测表名（如 sim_f30002_overvoltage）"
    )
    default_window_mode: Mapped[str] = mapped_column(
        Enum("last_seconds", "range", "none", create_constraint=True),
        server_default="last_seconds",
        comment="默认时间窗模式",
    )
    default_last_seconds: Mapped[int | None] = mapped_column(
        UINT, server_default="3600", comment="相对窗口秒数"
    )
    default_start_ms: Mapped[int | None] = mapped_column(
        BIG_UINT, comment="固定窗口起始 Epoch 毫秒"
    )
    default_end_ms: Mapped[int | None] = mapped_column(
        BIG_UINT, comment="固定窗口结束 Epoch 毫秒"
    )
    manual_scope: Mapped[str] = mapped_column(
        Enum("global", "private", "all", create_constraint=True),
        server_default="all",
        comment="检索手册范围",
    )
    model_name: Mapped[str | None] = mapped_column(
        String(64), comment="指定模型覆盖，NULL 使用系统默认"
    )
    message_count: Mapped[int] = mapped_column(
        UINT, server_default="0", comment="消息总数快照"
    )
    total_tokens: Mapped[int] = mapped_column(
        UINT, server_default="0", comment="累计 Token 消耗"
    )
    is_archived: Mapped[bool] = mapped_column(
        Boolean, server_default="0", comment="是否归档/软删除"
    )
    last_message_at: Mapped[datetime | None] = mapped_column(
        UTC_DATETIME, comment="最近活跃时间"
    )
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME,
        server_default=TimestampDefault(on_update=True),
        onupdate=TimestampDefault(),
    )

    __table_args__ = (
        Index("idx_sessions_user_active", "user_id", "is_archived", updated_at.desc()),
        {**MYSQL_OPTIONS, "comment": "用户诊断会话表"},
    )


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(
        BIG_UINT.with_variant(Integer(), "sqlite"),
        primary_key=True,
        comment="自增消息 ID",
    )
    session_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("sessions.id", name="fk_messages_session", ondelete="CASCADE"),
        comment="所属会话 ID",
    )
    run_id: Mapped[str | None] = mapped_column(
        CHAR(36), comment="产生该消息的 Run ID（user 消息可绑定触发的 run_id）"
    )
    seq_no: Mapped[int] = mapped_column(UINT, comment="会话内严格递增序号（从 1 开始）")
    role: Mapped[str] = mapped_column(
        Enum("user", "assistant", "tool_result", create_constraint=True),
        comment="对应 UserMessage / AssistantMessage / ToolResultMessage",
    )
    content: Mapped[str] = mapped_column(MEDIUM_TEXT, comment="消息文本内容")
    tool_calls_json: Mapped[list | None] = mapped_column(
        JSON(none_as_null=True),
        comment="AssistantMessage.tool_calls: [{id, name, arguments}]",
    )
    tool_call_id: Mapped[str | None] = mapped_column(
        String(128), comment="ToolResultMessage.tool_call_id"
    )
    tool_name: Mapped[str | None] = mapped_column(
        String(64), comment="冗余工具名，便于前端渲染与统计"
    )
    is_error: Mapped[bool] = mapped_column(
        Boolean, server_default="0", comment="ToolResultMessage.is_error"
    )
    error_code: Mapped[str | None] = mapped_column(
        String(64), comment="ToolResultMessage.error_code"
    )
    details_json: Mapped[dict | None] = mapped_column(
        JSON(none_as_null=True), comment="ToolResultMessage.details（含结构化证据回执）"
    )
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )

    __table_args__ = (
        UniqueConstraint("session_id", "seq_no", name="uk_messages_session_seq"),
        Index("idx_messages_session_run", "session_id", "run_id"),
        {**MYSQL_OPTIONS, "comment": "会话完整消息历史表"},
    )


class RunTrace(Base):
    __tablename__ = "run_traces"
    run_id: Mapped[str] = mapped_column(
        CHAR(36), primary_key=True, default=new_id, comment="与 RunEvent.run_id 一致"
    )
    session_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("sessions.id", name="fk_traces_session", ondelete="CASCADE"),
        comment="所属会话 ID",
    )
    user_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", name="fk_traces_user", ondelete="CASCADE"),
        comment="归属用户 ID",
    )
    model_name: Mapped[str] = mapped_column(String(64), comment="实际调用的模型名称")
    status: Mapped[str] = mapped_column(
        Enum(
            "running",
            "completed",
            "failed",
            "turn_limit",
            "cancelled",
            "incomplete",
            create_constraint=True,
        ),
        server_default="running",
        comment="与 RunStatus 一致 + running",
    )
    error_code: Mapped[str | None] = mapped_column(
        String(64), comment="失败或中止错误码"
    )
    turns_count: Mapped[int] = mapped_column(UINT, server_default="0", comment="总轮次")
    tool_calls_count: Mapped[int] = mapped_column(
        UINT, server_default="0", comment="工具调用总次数"
    )
    duration_ms: Mapped[float] = mapped_column(
        Double, server_default="0", comment="总耗时 (ms)"
    )
    input_tokens: Mapped[int] = mapped_column(
        UINT, server_default="0", comment="输入 Token 数"
    )
    output_tokens: Mapped[int] = mapped_column(
        UINT, server_default="0", comment="输出 Token 数"
    )
    total_tokens: Mapped[int] = mapped_column(
        UINT, server_default="0", comment="总 Token 数"
    )
    spans_json: Mapped[dict | list | None] = mapped_column(
        JSON(none_as_null=True),
        comment="TraceRecorder 输出的 turns/tools 耗时明细（含 tool_interval 相对偏移）",
    )
    started_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )
    finished_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    idempotency_key: Mapped[str | None] = mapped_column(
        String(128).with_variant(String(128, collation="utf8mb4_bin"), "mysql")
    )
    request_fingerprint: Mapped[str | None] = mapped_column(CHAR(64))
    last_checkpoint_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    worker_id: Mapped[str | None] = mapped_column(String(64))
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), server_default="0"
    )

    request_id: Mapped[str | None] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(64))

    __table_args__ = (
        Index("idx_traces_user_time", "user_id", started_at.desc()),
        Index("idx_traces_session_time", "session_id", started_at.desc()),
        Index("idx_traces_status", "status"),
        Index(
            "uk_traces_user_session_idem",
            "user_id",
            "session_id",
            "idempotency_key",
            unique=True,
        ),
        Index("idx_traces_status_heartbeat", "status", "heartbeat_at"),
        {**MYSQL_OPTIONS, "comment": "Agent 运行 Trace 与用量表"},
    )


class UserQuota(Base):
    __tablename__ = "user_quotas"
    user_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", name="fk_quota_user", ondelete="CASCADE"),
        primary_key=True,
    )
    daily_token_limit: Mapped[int | None] = mapped_column(BIG_UINT)
    daily_cost_limit_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    max_concurrent_runs: Mapped[int | None] = mapped_column(TINY_UINT)
    updated_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )
    __table_args__ = MYSQL_OPTIONS


class DiagnosisRecord(Base):
    __tablename__ = "diagnosis_records"
    id: Mapped[str] = mapped_column(
        CHAR(36), primary_key=True, default=new_id, comment="诊断记录 UUID"
    )
    user_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", name="fk_diag_user", ondelete="CASCADE"),
        comment="归属用户 ID（强隔离）",
    )
    session_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("sessions.id", name="fk_diag_session", ondelete="CASCADE"),
        comment="关联会话 ID",
    )
    run_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("run_traces.run_id", name="fk_diag_run", ondelete="CASCADE"),
        comment="产出该记录的 Run ID",
    )
    subject_type: Mapped[str] = mapped_column(
        Enum(
            "fault",
            "alarm",
            "anomaly",
            "normal",
            "insufficient_evidence",
            create_constraint=True,
        ),
        comment="对应 DiagnosisRecord.subject_type",
    )
    title: Mapped[str] = mapped_column(String(200), comment="诊断标题")
    summary: Mapped[str] = mapped_column(Text, comment="诊断结论摘要")
    table_name: Mapped[str] = mapped_column(String(64), comment="遥测设备源表名")
    profile_version: Mapped[str] = mapped_column(String(64), comment="字段配置版本")
    primary_code: Mapped[str | None] = mapped_column(
        String(16), comment="主故障/报警码（如 F30002），便于检索筛选"
    )
    requested_range_beijing: Mapped[str] = mapped_column(
        String(128), comment="请求时间窗（北京时间描述）"
    )
    coverage_summary: Mapped[str] = mapped_column(
        String(255), comment="覆盖与数据缺口摘要"
    )
    record_json: Mapped[dict] = mapped_column(
        JSON(none_as_null=True),
        comment="完整校验通过的 DiagnosisRecord JSON（events/telemetry_claims/manual_causes/pending_checks/limitations）",
    )
    markdown_report: Mapped[str | None] = mapped_column(
        MEDIUM_TEXT, comment="最终渲染或生成的中文 Markdown 诊断报告"
    )
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )
    source_tool_call_id: Mapped[str | None] = mapped_column(
        String(128).with_variant(String(128, collation="utf8mb4_bin"), "mysql")
    )

    __table_args__ = (
        Index("uk_diag_run_tool_call", "run_id", "source_tool_call_id", unique=True),
        Index("idx_diag_user_time", "user_id", created_at.desc()),
        Index("idx_diag_user_source_code", "user_id", "table_name", "primary_code"),
        Index("idx_diag_session", "session_id"),
        {**MYSQL_OPTIONS, "comment": "核验通过的结构化故障诊断归档表"},
    )


class Manual(Base):
    __tablename__ = "manuals"
    id: Mapped[str] = mapped_column(
        CHAR(36), primary_key=True, default=new_id, comment="手册 UUID"
    )
    owner_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", name="fk_manuals_owner", ondelete="CASCADE"),
        comment="上传者用户 ID",
    )
    scope: Mapped[str] = mapped_column(
        Enum("global", "private", create_constraint=True),
        server_default="private",
        comment="global 仅 admin 可建，全体可读；private 仅 owner 可见",
    )
    file_name: Mapped[str] = mapped_column(String(255), comment="原始上传文件名")
    file_size_bytes: Mapped[int] = mapped_column(BIG_UINT, comment="PDF 文件大小")
    sha256: Mapped[str] = mapped_column(
        CHAR(64), comment="PDF 内容 SHA-256（同 scope/owner 下防重复上传）"
    )
    storage_rel_path: Mapped[str] = mapped_column(
        String(512), comment="相对 storage 根目录的安全路径（禁止前端直接拼接）"
    )
    document_number: Mapped[str] = mapped_column(
        String(80), comment="ManualEdition.document_number（如 A5E03379753）"
    )
    edition: Mapped[str] = mapped_column(
        String(80), comment="ManualEdition.edition（如 04/2018）"
    )
    language: Mapped[str] = mapped_column(
        String(32), server_default="en", comment="ManualEdition.language"
    )
    device_series: Mapped[str] = mapped_column(
        String(80), comment="ManualEdition.device_series（如 G120_SIM）"
    )
    control_units_json: Mapped[list] = mapped_column(
        JSON(none_as_null=True), comment="ManualEdition.control_units 字符串数组"
    )
    firmware_versions_json: Mapped[list] = mapped_column(
        JSON(none_as_null=True), comment="ManualEdition.firmware_versions 字符串数组"
    )
    page_start: Mapped[int | None] = mapped_column(
        UINT, comment="用户指定起始页（可空，由书签自动探测）"
    )
    page_end: Mapped[int | None] = mapped_column(UINT, comment="用户指定结束页")
    indexed_entries_count: Mapped[int] = mapped_column(
        UINT, server_default="0", comment="成功解析的故障/报警条目数"
    )
    has_vectors: Mapped[bool] = mapped_column(
        Boolean, server_default="0", comment="是否已构建向量索引"
    )
    status: Mapped[str] = mapped_column(
        Enum("pending", "indexing", "ready", "failed", create_constraint=True),
        server_default="pending",
        comment="当前可用状态",
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, comment="最近一次导入/向量化失败原因"
    )
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )
    updated_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME,
        server_default=TimestampDefault(on_update=True),
        onupdate=TimestampDefault(),
    )

    __table_args__ = (
        Index("idx_manuals_scope_owner", "scope", "owner_id", created_at.desc()),
        Index("idx_manuals_doc_series", "document_number", "device_series"),
        Index("idx_manuals_sha256", "sha256"),
        {**MYSQL_OPTIONS, "comment": "设备 PDF 手册与索引元数据表"},
    )


class ManualJob(Base):
    __tablename__ = "manual_jobs"
    id: Mapped[str] = mapped_column(
        CHAR(36), primary_key=True, default=new_id, comment="任务 UUID"
    )
    manual_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("manuals.id", name="fk_manual_jobs_manual", ondelete="CASCADE"),
        comment="关联手册 ID",
    )
    user_id: Mapped[str] = mapped_column(
        CHAR(36),
        ForeignKey("users.id", name="fk_manual_jobs_user", ondelete="CASCADE"),
        comment="触发用户 ID",
    )
    job_type: Mapped[str] = mapped_column(
        Enum(
            "import_and_embed",
            "rebuild_vectors",
            "delete_from_index",
            create_constraint=True,
        ),
        server_default="import_and_embed",
    )
    status: Mapped[str] = mapped_column(
        Enum(
            "pending",
            "parsing",
            "indexing",
            "embedding",
            "succeeded",
            "failed",
            create_constraint=True,
        ),
        server_default="pending",
        comment="任务状态机",
    )
    progress_pct: Mapped[int] = mapped_column(
        TINY_UINT, server_default="0", comment="进度百分比 0..100"
    )
    log_summary: Mapped[str | None] = mapped_column(
        Text, comment="关键日志或统计 JSON（解析页码范围、条目数、耗时）"
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, comment="失败堆栈摘要（如 ManualImportError 原因）"
    )
    started_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    finished_at: Mapped[datetime | None] = mapped_column(UTC_DATETIME)
    created_at: Mapped[datetime] = mapped_column(
        UTC_DATETIME, server_default=TimestampDefault()
    )

    __table_args__ = (
        Index("idx_manual_jobs_manual", "manual_id", created_at.desc()),
        Index("idx_manual_jobs_user_status", "user_id", "status"),
        {**MYSQL_OPTIONS, "comment": "PDF 手册异步建库任务状态表"},
    )

"""initial_schema"""

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    mysql_database = op.get_bind().dialect.name == "mysql"
    now = sa.text("CURRENT_TIMESTAMP(3)" if mysql_database else "CURRENT_TIMESTAMP")
    updated = (
        sa.text("CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)")
        if mysql_database
        else now
    )
    op.create_table(
        "users",
        sa.Column("id", sa.CHAR(length=36), nullable=False, comment="用户 UUID"),
        sa.Column(
            "username",
            sa.String(length=64).with_variant(
                sa.String(length=64, collation="NOCASE"), "sqlite"
            ),
            nullable=False,
            comment="登录用户名（唯一）",
        ),
        sa.Column(
            "email",
            sa.String(length=128).with_variant(
                sa.String(length=128, collation="NOCASE"), "sqlite"
            ),
            nullable=False,
            comment="邮箱（唯一）",
        ),
        sa.Column(
            "display_name", sa.String(length=64), nullable=False, comment="展示名称"
        ),
        sa.Column(
            "password_hash",
            sa.String(length=255),
            nullable=False,
            comment="Argon2/bcrypt 密码哈希",
        ),
        sa.Column(
            "role",
            sa.Enum("engineer", "admin", create_constraint=True),
            server_default="engineer",
            nullable=False,
            comment="RBAC 角色",
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default="1",
            nullable=False,
            comment="账号是否启用",
        ),
        sa.Column(
            "last_login_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
            comment="最近登录时间 (UTC)",
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=updated,
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uk_users_email"),
        sa.UniqueConstraint("username", name="uk_users_username"),
        comment="平台用户表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_users_role_active", "users", ["role", "is_active"], unique=False
    )
    op.create_table(
        "manuals",
        sa.Column("id", sa.CHAR(length=36), nullable=False, comment="手册 UUID"),
        sa.Column(
            "owner_id", sa.CHAR(length=36), nullable=False, comment="上传者用户 ID"
        ),
        sa.Column(
            "scope",
            sa.Enum("global", "private", create_constraint=True),
            server_default="private",
            nullable=False,
            comment="global 仅 admin 可建，全体可读；private 仅 owner 可见",
        ),
        sa.Column(
            "file_name", sa.String(length=255), nullable=False, comment="原始上传文件名"
        ),
        sa.Column(
            "file_size_bytes",
            sa.BigInteger().with_variant(mysql.BIGINT(unsigned=True), "mysql"),
            nullable=False,
            comment="PDF 文件大小",
        ),
        sa.Column(
            "sha256",
            sa.CHAR(length=64),
            nullable=False,
            comment="PDF 内容 SHA-256（同 scope/owner 下防重复上传）",
        ),
        sa.Column(
            "storage_rel_path",
            sa.String(length=512),
            nullable=False,
            comment="相对 storage 根目录的安全路径（禁止前端直接拼接）",
        ),
        sa.Column(
            "document_number",
            sa.String(length=80),
            nullable=False,
            comment="ManualEdition.document_number（如 A5E03379753）",
        ),
        sa.Column(
            "edition",
            sa.String(length=80),
            nullable=False,
            comment="ManualEdition.edition（如 04/2018）",
        ),
        sa.Column(
            "language",
            sa.String(length=32),
            server_default="en",
            nullable=False,
            comment="ManualEdition.language",
        ),
        sa.Column(
            "device_series",
            sa.String(length=80),
            nullable=False,
            comment="ManualEdition.device_series（如 G120_SIM）",
        ),
        sa.Column(
            "control_units_json",
            sa.JSON(none_as_null=True),
            nullable=False,
            comment="ManualEdition.control_units 字符串数组",
        ),
        sa.Column(
            "firmware_versions_json",
            sa.JSON(none_as_null=True),
            nullable=False,
            comment="ManualEdition.firmware_versions 字符串数组",
        ),
        sa.Column(
            "page_start",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            nullable=True,
            comment="用户指定起始页（可空，由书签自动探测）",
        ),
        sa.Column(
            "page_end",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            nullable=True,
            comment="用户指定结束页",
        ),
        sa.Column(
            "indexed_entries_count",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="成功解析的故障/报警条目数",
        ),
        sa.Column(
            "has_vectors",
            sa.Boolean(),
            server_default="0",
            nullable=False,
            comment="是否已构建向量索引",
        ),
        sa.Column(
            "status",
            sa.Enum("pending", "indexing", "ready", "failed", create_constraint=True),
            server_default="pending",
            nullable=False,
            comment="当前可用状态",
        ),
        sa.Column(
            "error_message",
            sa.Text(),
            nullable=True,
            comment="最近一次导入/向量化失败原因",
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=updated,
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name="fk_manuals_owner", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="设备 PDF 手册与索引元数据表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_manuals_scope_owner",
        "manuals",
        ["scope", "owner_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_manuals_doc_series",
        "manuals",
        ["document_number", "device_series"],
        unique=False,
    )
    op.create_index("idx_manuals_sha256", "manuals", ["sha256"], unique=False)
    op.create_table(
        "refresh_tokens",
        sa.Column("id", sa.CHAR(length=36), nullable=False, comment="Token 记录 UUID"),
        sa.Column("user_id", sa.CHAR(length=36), nullable=False, comment="所属用户 ID"),
        sa.Column(
            "token_hash",
            sa.CHAR(length=64),
            nullable=False,
            comment="Refresh Token SHA-256 哈希（不存明文）",
        ),
        sa.Column(
            "user_agent", sa.String(length=255), nullable=True, comment="客户端 UA"
        ),
        sa.Column("ip_address", sa.String(length=64), nullable=True, comment="登录 IP"),
        sa.Column(
            "expires_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=False,
            comment="过期时间 (UTC)",
        ),
        sa.Column(
            "revoked_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
            comment="吊销时间，NULL 表示有效",
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_refresh_tokens_user", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash", name="uk_refresh_tokens_hash"),
        comment="Refresh Token 吊销与会话管理表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_refresh_tokens_user_exp",
        "refresh_tokens",
        ["user_id", "expires_at"],
        unique=False,
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.CHAR(length=36), nullable=False, comment="会话 UUID"),
        sa.Column(
            "user_id",
            sa.CHAR(length=36),
            nullable=False,
            comment="归属用户 ID（强隔离字段）",
        ),
        sa.Column(
            "title",
            sa.String(length=160),
            server_default="新诊断会话",
            nullable=False,
            comment="会话标题",
        ),
        sa.Column(
            "default_source",
            sa.String(length=64),
            nullable=True,
            comment="默认遥测表名（如 sim_f30002_overvoltage）",
        ),
        sa.Column(
            "default_window_mode",
            sa.Enum("last_seconds", "range", "none", create_constraint=True),
            server_default="last_seconds",
            nullable=False,
            comment="默认时间窗模式",
        ),
        sa.Column(
            "default_last_seconds",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="3600",
            nullable=True,
            comment="相对窗口秒数",
        ),
        sa.Column(
            "default_start_ms",
            sa.BigInteger().with_variant(mysql.BIGINT(unsigned=True), "mysql"),
            nullable=True,
            comment="固定窗口起始 Epoch 毫秒",
        ),
        sa.Column(
            "default_end_ms",
            sa.BigInteger().with_variant(mysql.BIGINT(unsigned=True), "mysql"),
            nullable=True,
            comment="固定窗口结束 Epoch 毫秒",
        ),
        sa.Column(
            "manual_scope",
            sa.Enum("global", "private", "all", create_constraint=True),
            server_default="all",
            nullable=False,
            comment="检索手册范围",
        ),
        sa.Column(
            "model_name",
            sa.String(length=64),
            nullable=True,
            comment="指定模型覆盖，NULL 使用系统默认",
        ),
        sa.Column(
            "message_count",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="消息总数快照",
        ),
        sa.Column(
            "total_tokens",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="累计 Token 消耗",
        ),
        sa.Column(
            "is_archived",
            sa.Boolean(),
            server_default="0",
            nullable=False,
            comment="是否归档/软删除",
        ),
        sa.Column(
            "last_message_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
            comment="最近活跃时间",
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=updated,
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_sessions_user", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="用户诊断会话表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_sessions_user_active",
        "sessions",
        ["user_id", "is_archived", sa.text("updated_at DESC")],
    )
    op.create_table(
        "manual_jobs",
        sa.Column("id", sa.CHAR(length=36), nullable=False, comment="任务 UUID"),
        sa.Column(
            "manual_id", sa.CHAR(length=36), nullable=False, comment="关联手册 ID"
        ),
        sa.Column("user_id", sa.CHAR(length=36), nullable=False, comment="触发用户 ID"),
        sa.Column(
            "job_type",
            sa.Enum(
                "import_and_embed",
                "rebuild_vectors",
                "delete_from_index",
                create_constraint=True,
            ),
            server_default="import_and_embed",
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "parsing",
                "indexing",
                "embedding",
                "succeeded",
                "failed",
                create_constraint=True,
            ),
            server_default="pending",
            nullable=False,
            comment="任务状态机",
        ),
        sa.Column(
            "progress_pct",
            sa.SmallInteger().with_variant(mysql.TINYINT(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="进度百分比 0..100",
        ),
        sa.Column(
            "log_summary",
            sa.Text(),
            nullable=True,
            comment="关键日志或统计 JSON（解析页码范围、条目数、耗时）",
        ),
        sa.Column(
            "error_message",
            sa.Text(),
            nullable=True,
            comment="失败堆栈摘要（如 ManualImportError 原因）",
        ),
        sa.Column(
            "started_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
        ),
        sa.Column(
            "finished_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["manual_id"],
            ["manuals.id"],
            name="fk_manual_jobs_manual",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_manual_jobs_user", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="PDF 手册异步建库任务状态表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_manual_jobs_manual",
        "manual_jobs",
        ["manual_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_manual_jobs_user_status",
        "manual_jobs",
        ["user_id", "status"],
        unique=False,
    )
    op.create_table(
        "messages",
        sa.Column(
            "id",
            sa.BigInteger()
            .with_variant(mysql.BIGINT(unsigned=True), "mysql")
            .with_variant(sa.Integer(), "sqlite"),
            nullable=False,
            comment="自增消息 ID",
        ),
        sa.Column(
            "session_id", sa.CHAR(length=36), nullable=False, comment="所属会话 ID"
        ),
        sa.Column(
            "run_id",
            sa.CHAR(length=36),
            nullable=True,
            comment="产生该消息的 Run ID（user 消息可绑定触发的 run_id）",
        ),
        sa.Column(
            "seq_no",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            nullable=False,
            comment="会话内严格递增序号（从 1 开始）",
        ),
        sa.Column(
            "role",
            sa.Enum("user", "assistant", "tool_result", create_constraint=True),
            nullable=False,
            comment="对应 UserMessage / AssistantMessage / ToolResultMessage",
        ),
        sa.Column(
            "content",
            sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"),
            nullable=False,
            comment="消息文本内容",
        ),
        sa.Column(
            "tool_calls_json",
            sa.JSON(none_as_null=True),
            nullable=True,
            comment="AssistantMessage.tool_calls: [{id, name, arguments}]",
        ),
        sa.Column(
            "tool_call_id",
            sa.String(length=128),
            nullable=True,
            comment="ToolResultMessage.tool_call_id",
        ),
        sa.Column(
            "tool_name",
            sa.String(length=64),
            nullable=True,
            comment="冗余工具名，便于前端渲染与统计",
        ),
        sa.Column(
            "is_error",
            sa.Boolean(),
            server_default="0",
            nullable=False,
            comment="ToolResultMessage.is_error",
        ),
        sa.Column(
            "error_code",
            sa.String(length=64),
            nullable=True,
            comment="ToolResultMessage.error_code",
        ),
        sa.Column(
            "details_json",
            sa.JSON(none_as_null=True),
            nullable=True,
            comment="ToolResultMessage.details（含结构化证据回执）",
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name="fk_messages_session",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "seq_no", name="uk_messages_session_seq"),
        comment="会话完整消息历史表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_messages_session_run", "messages", ["session_id", "run_id"], unique=False
    )
    op.create_table(
        "run_traces",
        sa.Column(
            "run_id",
            sa.CHAR(length=36),
            nullable=False,
            comment="与 RunEvent.run_id 一致",
        ),
        sa.Column(
            "session_id", sa.CHAR(length=36), nullable=False, comment="所属会话 ID"
        ),
        sa.Column("user_id", sa.CHAR(length=36), nullable=False, comment="归属用户 ID"),
        sa.Column(
            "model_name",
            sa.String(length=64),
            nullable=False,
            comment="实际调用的模型名称",
        ),
        sa.Column(
            "status",
            sa.Enum(
                "running",
                "completed",
                "failed",
                "turn_limit",
                "cancelled",
                "incomplete",
                create_constraint=True,
            ),
            server_default="running",
            nullable=False,
            comment="与 RunStatus 一致 + running",
        ),
        sa.Column(
            "error_code",
            sa.String(length=64),
            nullable=True,
            comment="失败或中止错误码",
        ),
        sa.Column(
            "turns_count",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="总轮次",
        ),
        sa.Column(
            "tool_calls_count",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="工具调用总次数",
        ),
        sa.Column(
            "duration_ms",
            sa.Double(),
            server_default="0",
            nullable=False,
            comment="总耗时 (ms)",
        ),
        sa.Column(
            "input_tokens",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="输入 Token 数",
        ),
        sa.Column(
            "output_tokens",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="输出 Token 数",
        ),
        sa.Column(
            "total_tokens",
            sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql"),
            server_default="0",
            nullable=False,
            comment="总 Token 数",
        ),
        sa.Column(
            "spans_json",
            sa.JSON(none_as_null=True),
            nullable=True,
            comment="TraceRecorder 输出的 turns/tools 耗时明细（含 tool_interval 相对偏移）",
        ),
        sa.Column(
            "started_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.Column(
            "finished_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name="fk_traces_session",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_traces_user", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("run_id"),
        comment="Agent 运行 Trace 与用量表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_traces_session_time",
        "run_traces",
        ["session_id", sa.text("started_at DESC")],
    )
    op.create_index(
        "idx_traces_user_time", "run_traces", ["user_id", sa.text("started_at DESC")]
    )
    op.create_index("idx_traces_status", "run_traces", ["status"], unique=False)
    op.create_table(
        "diagnosis_records",
        sa.Column("id", sa.CHAR(length=36), nullable=False, comment="诊断记录 UUID"),
        sa.Column(
            "user_id",
            sa.CHAR(length=36),
            nullable=False,
            comment="归属用户 ID（强隔离）",
        ),
        sa.Column(
            "session_id", sa.CHAR(length=36), nullable=False, comment="关联会话 ID"
        ),
        sa.Column(
            "run_id", sa.CHAR(length=36), nullable=False, comment="产出该记录的 Run ID"
        ),
        sa.Column(
            "subject_type",
            sa.Enum(
                "fault",
                "alarm",
                "anomaly",
                "normal",
                "insufficient_evidence",
                create_constraint=True,
            ),
            nullable=False,
            comment="对应 DiagnosisRecord.subject_type",
        ),
        sa.Column("title", sa.String(length=200), nullable=False, comment="诊断标题"),
        sa.Column("summary", sa.Text(), nullable=False, comment="诊断结论摘要"),
        sa.Column(
            "table_name", sa.String(length=64), nullable=False, comment="遥测设备源表名"
        ),
        sa.Column(
            "profile_version",
            sa.String(length=64),
            nullable=False,
            comment="字段配置版本",
        ),
        sa.Column(
            "primary_code",
            sa.String(length=16),
            nullable=True,
            comment="主故障/报警码（如 F30002），便于检索筛选",
        ),
        sa.Column(
            "requested_range_beijing",
            sa.String(length=128),
            nullable=False,
            comment="请求时间窗（北京时间描述）",
        ),
        sa.Column(
            "coverage_summary",
            sa.String(length=255),
            nullable=False,
            comment="覆盖与数据缺口摘要",
        ),
        sa.Column(
            "record_json",
            sa.JSON(none_as_null=True),
            nullable=False,
            comment="完整校验通过的 DiagnosisRecord JSON（events/telemetry_claims/manual_causes/pending_checks/limitations）",
        ),
        sa.Column(
            "markdown_report",
            sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql"),
            nullable=True,
            comment="最终渲染或生成的中文 Markdown 诊断报告",
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            server_default=now,
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["run_traces.run_id"], name="fk_diag_run", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["sessions.id"], name="fk_diag_session", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_diag_user", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        comment="核验通过的结构化故障诊断归档表",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        mysql_engine="InnoDB",
    )
    op.create_index(
        "idx_diag_user_time",
        "diagnosis_records",
        ["user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_diag_session", "diagnosis_records", ["session_id"], unique=False
    )
    op.create_index(
        "idx_diag_user_source_code",
        "diagnosis_records",
        ["user_id", "table_name", "primary_code"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("diagnosis_records")
    op.drop_table("run_traces")
    op.drop_table("messages")
    op.drop_table("manual_jobs")
    op.drop_table("sessions")
    op.drop_table("refresh_tokens")
    op.drop_table("manuals")
    op.drop_table("users")

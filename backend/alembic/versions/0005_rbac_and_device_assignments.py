"""Three roles and per-user device assignments."""

import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def change_role(old, new):
    # SQLite reflection loses string collation during table recreation.
    columns = [
        sa.Column(name, sa.String(size, collation="NOCASE"), nullable=False)
        for name, size in (("username", 64), ("email", 128))
    ]
    with op.batch_alter_table("users", reflect_args=columns) as batch:
        batch.alter_column(
            "role",
            existing_type=sa.Enum(*old, create_constraint=True),
            type_=sa.Enum(*new, create_constraint=True),
            server_default=new[0],
            existing_nullable=False,
            existing_comment="RBAC 角色",
        )


def upgrade():
    change_role(("engineer", "admin"), ("guest", "engineer", "admin"))
    now = (
        "CURRENT_TIMESTAMP(3)"
        if op.get_bind().dialect.name == "mysql"
        else "CURRENT_TIMESTAMP"
    )
    op.create_table(
        "user_device_assignments",
        sa.Column("id", sa.CHAR(36), primary_key=True),
        sa.Column(
            "user_id",
            sa.CHAR(36),
            sa.ForeignKey("users.id", name="fk_uda_user", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("table_name", sa.String(64), nullable=False),
        sa.Column(
            "assigned_by",
            sa.CHAR(36),
            sa.ForeignKey("users.id", name="fk_uda_admin", ondelete="SET NULL"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql"),
            nullable=False,
            server_default=sa.text(now),
        ),
        sa.UniqueConstraint("user_id", "table_name", name="uk_user_device"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
        mysql_collate="utf8mb4_unicode_ci",
        comment="用户负责设备分配表",
    )
    op.create_index("idx_user_device_table", "user_device_assignments", ["table_name"])


def downgrade():
    # The old release has no read-only role. Disable converted accounts.
    op.execute("UPDATE users SET role='engineer', is_active=0 WHERE role='guest'")
    op.drop_table("user_device_assignments")
    change_role(("guest", "engineer", "admin"), ("engineer", "admin"))

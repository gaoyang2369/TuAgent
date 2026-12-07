"""observability_trace_ids"""

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run_traces", sa.Column("request_id", sa.String(64), nullable=True))
    op.add_column("run_traces", sa.Column("trace_id", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("run_traces", "trace_id")
    op.drop_column("run_traces", "request_id")

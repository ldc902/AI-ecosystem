"""Add durable workflow session directory.

Revision ID: 0057_workflow_sessions
Revises: 0056_session_scoped_memory
"""
from alembic import op
import sqlalchemy as sa


revision = "0057_workflow_sessions"
down_revision = "0056_session_scoped_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_sessions",
        sa.Column("id", sa.String(length=128), primary_key=True),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("archived", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("agent_ids", sa.JSON(), nullable=False),
        sa.Column("run_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workflow_sessions_updated", "workflow_sessions", ["updated_at"])
    op.create_index("ix_workflow_sessions_last_run_at", "workflow_sessions", ["last_run_at"])


def downgrade() -> None:
    op.drop_index("ix_workflow_sessions_last_run_at", table_name="workflow_sessions")
    op.drop_index("ix_workflow_sessions_updated", table_name="workflow_sessions")
    op.drop_table("workflow_sessions")

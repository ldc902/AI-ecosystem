"""Persist bounded shared workflow history for participating agents."""
from alembic import op
import sqlalchemy as sa


revision = "0030_workflow_shared_memory"
down_revision = "0029_agent_usage_metering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_memory_entries",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("workflow_id", sa.String(length=36), nullable=False, server_default="workspace"),
        sa.Column(
            "agent_id", sa.String(length=36),
            sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "run_id", sa.String(length=36),
            sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("context_summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("response", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="completed"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "workflow_id", "agent_id", "run_id",
            name="uq_workflow_memory_workflow_agent_run",
        ),
    )
    op.create_index(
        "ix_workflow_memory_workflow_created",
        "workflow_memory_entries",
        ["workflow_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workflow_memory_workflow_created",
        table_name="workflow_memory_entries",
    )
    op.drop_table("workflow_memory_entries")

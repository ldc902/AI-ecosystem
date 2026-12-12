"""Index agent memory by last update time.

Revision ID: 0033_memory_updated_at_indexes
Revises: 0032_shared_workflow_memory_privacy
"""
from alembic import op


revision = "0033_memory_updated_at_indexes"
down_revision = "0032_shared_workflow_memory_privacy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_agent_memory_agent_updated",
        "agent_memory_entries",
        ["agent_id", "updated_at"],
    )
    op.create_index(
        "ix_workflow_memory_workflow_updated",
        "workflow_memory_entries",
        ["workflow_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workflow_memory_workflow_updated",
        table_name="workflow_memory_entries",
    )
    op.drop_index(
        "ix_agent_memory_agent_updated",
        table_name="agent_memory_entries",
    )

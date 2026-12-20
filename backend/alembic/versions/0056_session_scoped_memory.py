"""Add session scope to private and shared agent memory.

Revision ID: 0056_session_scoped_memory
Revises: 0055_agent_execution_plans
"""
from alembic import op
import sqlalchemy as sa


revision = "0056_session_scoped_memory"
down_revision = "0055_agent_execution_plans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_memory_entries", sa.Column("session_id", sa.String(length=128), nullable=True))
    op.add_column("workflow_memory_entries", sa.Column("session_id", sa.String(length=128), nullable=True))
    op.create_index("ix_agent_memory_agent_session_updated", "agent_memory_entries", ["agent_id", "session_id", "updated_at"])
    op.create_index("ix_workflow_memory_session_updated", "workflow_memory_entries", ["workflow_id", "session_id", "updated_at"])


def downgrade() -> None:
    op.drop_index("ix_workflow_memory_session_updated", table_name="workflow_memory_entries")
    op.drop_index("ix_agent_memory_agent_session_updated", table_name="agent_memory_entries")
    op.drop_column("workflow_memory_entries", "session_id")
    op.drop_column("agent_memory_entries", "session_id")

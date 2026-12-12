"""Add idempotency key for agent-created autonomy schedules.

Revision ID: 0035_autonomy_schedule_idempotency
Revises: 0034_agent_autonomy_schedules
"""
from alembic import op
import sqlalchemy as sa


revision = "0035_autonomy_schedule_idempotency"
down_revision = "0034_agent_autonomy_schedules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_autonomy_schedules",
        sa.Column("creation_key", sa.String(length=180), nullable=True),
    )
    op.create_index(
        "uq_agent_autonomy_schedules_creation_key",
        "agent_autonomy_schedules",
        ["creation_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index(
        "uq_agent_autonomy_schedules_creation_key",
        table_name="agent_autonomy_schedules",
    )
    op.drop_column("agent_autonomy_schedules", "creation_key")

"""Persist structured pre-action plans on agent execution records.

Revision ID: 0055_agent_execution_plans
Revises: 0054_integration_health_state
"""
from alembic import op
import sqlalchemy as sa


revision = "0055_agent_execution_plans"
down_revision = "0054_integration_health_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_executions",
        sa.Column("execution_plan", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agent_executions", "execution_plan")

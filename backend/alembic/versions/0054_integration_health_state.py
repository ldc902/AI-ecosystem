"""Persist MCP registry health checks for shared integration connections.

Revision ID: 0054_integration_health_state
Revises: 0053_workflow_execution_snapshot
"""
from alembic import op
import sqlalchemy as sa


revision = "0054_integration_health_state"
down_revision = "0053_workflow_execution_snapshot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "integration_connections",
        sa.Column("last_health_check_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "integration_connections",
        sa.Column("last_health_error", sa.String(length=500), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("integration_connections", "last_health_error")
    op.drop_column("integration_connections", "last_health_check_at")

"""Add durable worker leases for workflow execution.

Revision ID: 0047_run_execution_leases
Revises: 0046_workflow_auto_spawn_mode
"""
from alembic import op
import sqlalchemy as sa


revision = "0047_run_execution_leases"
down_revision = "0046_workflow_auto_spawn_mode"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("execution_lease_token", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "runs",
        sa.Column("execution_lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "runs",
        sa.Column(
            "execution_attempts",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    op.create_index(
        "ix_runs_status_lease_expiry",
        "runs",
        ["status", "execution_lease_expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_runs_status_lease_expiry", table_name="runs")
    op.drop_column("runs", "execution_attempts")
    op.drop_column("runs", "execution_lease_expires_at")
    op.drop_column("runs", "execution_lease_token")

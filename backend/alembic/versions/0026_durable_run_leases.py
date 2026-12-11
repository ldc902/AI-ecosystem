"""Add durable leases and bounded retry metadata to workflow runs."""

from alembic import op
import sqlalchemy as sa


revision = "0026_durable_run_leases"
down_revision = "0025_common_agent_configuration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("execution_lease_owner", sa.String(length=120), nullable=True))
    op.add_column("runs", sa.Column("execution_lease_token", sa.String(length=36), nullable=True))
    op.add_column("runs", sa.Column("execution_lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("execution_heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("execution_attempts", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("runs", sa.Column("execution_max_attempts", sa.Integer(), nullable=False, server_default="5"))
    op.add_column("runs", sa.Column("execution_next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("runs", sa.Column("execution_last_error", sa.Text(), nullable=True))
    op.create_index("ix_runs_execution_lease_token", "runs", ["execution_lease_token"])
    op.create_index("ix_runs_execution_lease_expires_at", "runs", ["execution_lease_expires_at"])
    op.create_index(
        "ix_runs_queue_claim",
        "runs",
        ["status", "execution_next_attempt_at", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_runs_queue_claim", table_name="runs")
    op.drop_index("ix_runs_execution_lease_expires_at", table_name="runs")
    op.drop_index("ix_runs_execution_lease_token", table_name="runs")
    op.drop_column("runs", "execution_last_error")
    op.drop_column("runs", "execution_next_attempt_at")
    op.drop_column("runs", "execution_max_attempts")
    op.drop_column("runs", "execution_attempts")
    op.drop_column("runs", "execution_heartbeat_at")
    op.drop_column("runs", "execution_lease_expires_at")
    op.drop_column("runs", "execution_lease_token")
    op.drop_column("runs", "execution_lease_owner")

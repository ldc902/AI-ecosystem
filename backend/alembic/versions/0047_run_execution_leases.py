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
    """Reconcile a partially provisioned runs table before recording this revision.

    Some installations may already have one or more lease columns from an
    interrupted/manual schema change while alembic_version still records 0046.
    PostgreSQL correctly rejects ADD COLUMN in that state; inspect the live
    table and add only the missing objects so the normal upgrade can finish.
    """
    bind = op.get_bind()
    existing_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("runs")
    }
    expected_columns = (
        sa.Column("execution_lease_token", sa.String(length=64), nullable=True),
        sa.Column(
            "execution_lease_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "execution_attempts",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
    )
    for column in expected_columns:
        if column.name not in existing_columns:
            op.add_column("runs", column)

    expected_index_columns = ["status", "execution_lease_expires_at"]
    indexes = {
        index["name"]: list(index.get("column_names") or [])
        for index in sa.inspect(bind).get_indexes("runs")
    }
    index_name = "ix_runs_status_lease_expiry"
    if index_name not in indexes:
        op.create_index(
            index_name,
            "runs",
            expected_index_columns,
            unique=False,
        )
    elif indexes[index_name] != expected_index_columns:
        raise RuntimeError(
            f"Existing {index_name} index has unexpected columns: {indexes[index_name]!r}."
        )


def downgrade() -> None:
    op.drop_index("ix_runs_status_lease_expiry", table_name="runs")
    op.drop_column("runs", "execution_attempts")
    op.drop_column("runs", "execution_lease_expires_at")
    op.drop_column("runs", "execution_lease_token")

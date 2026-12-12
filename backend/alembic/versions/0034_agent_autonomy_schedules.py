"""Persist bounded recurring workflow objectives.

Revision ID: 0034_agent_autonomy_schedules
Revises: 0033_memory_updated_at_indexes
"""
from alembic import op
import sqlalchemy as sa


revision = "0034_agent_autonomy_schedules"
down_revision = "0033_memory_updated_at_indexes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_autonomy_schedules",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("workflow_request", sa.JSON(), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), server_default="3600", nullable=False),
        sa.Column("max_runs", sa.Integer(), server_default="24", nullable=False),
        sa.Column("runs_started", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_consecutive_failures", sa.Integer(), server_default="3", nullable=False),
        sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_id", sa.String(length=36), nullable=True),
        sa.Column("last_evaluated_run_id", sa.String(length=36), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["last_run_id"], ["runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["last_evaluated_run_id"], ["runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_autonomy_schedules_due",
        "agent_autonomy_schedules",
        ["enabled", "next_run_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_agent_autonomy_schedules_due",
        table_name="agent_autonomy_schedules",
    )
    op.drop_table("agent_autonomy_schedules")

"""Persist immutable base workflow graph snapshots for every run.

Revision ID: 0053_workflow_execution_snapshot
Revises: 0052_workflow_handoff_archive
"""
from alembic import op
import sqlalchemy as sa


revision = "0053_workflow_execution_snapshot"
down_revision = "0052_workflow_handoff_archive"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("workflow_snapshot", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("runs", "workflow_snapshot")

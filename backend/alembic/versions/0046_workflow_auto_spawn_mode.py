"""Persist the shared workflow's automatic child-agent creation mode.

Revision ID: 0046_workflow_auto_spawn_mode
Revises: 0045_google_perms_seed
"""
from alembic import op
import sqlalchemy as sa


revision = "0046_workflow_auto_spawn_mode"
down_revision = "0045_google_perms_seed"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_diagrams",
        sa.Column("auto_spawn_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("workflow_diagrams", "auto_spawn_enabled")

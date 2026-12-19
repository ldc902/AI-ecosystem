"""Archive typed workflow handoffs after a run reaches a terminal state.

Revision ID: 0052_workflow_handoff_archive
Revises: 0051_workflow_connection_ports
"""
from alembic import op
import sqlalchemy as sa


revision = "0052_workflow_handoff_archive"
down_revision = "0051_workflow_connection_ports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column(
            "workflow_handoffs",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("runs", "workflow_handoffs")

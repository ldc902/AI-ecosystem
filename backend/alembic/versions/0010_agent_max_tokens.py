"""Add per-agent output token budgets.

Revision ID: 0010_agent_max_tokens
Revises: 0009_saved_workflow_diagram
"""
from alembic import op
import sqlalchemy as sa


revision = "0010_agent_max_tokens"
down_revision = "0009_saved_workflow_diagram"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column(
            "max_tokens",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1200"),
        ),
    )


def downgrade() -> None:
    op.drop_column("agents", "max_tokens")

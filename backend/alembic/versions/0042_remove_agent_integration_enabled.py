"""Remove the legacy per-agent plugin enabled flag.

Revision ID: 0042_remove_agent_integration_enabled
Revises: 0041_remove_require_approval
"""
from alembic import op
import sqlalchemy as sa


revision = "0042_remove_agent_integration_enabled"
down_revision = "0041_remove_require_approval"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("agent_integration_access", "enabled")


def downgrade() -> None:
    op.add_column(
        "agent_integration_access",
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )

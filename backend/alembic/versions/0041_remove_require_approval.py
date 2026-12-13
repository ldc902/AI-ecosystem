"""Remove per-agent repeated write approval setting.

Revision ID: 0041_remove_require_approval
Revises: 0040_merge_plugin_histories
"""
from alembic import op
import sqlalchemy as sa


revision = "0041_remove_require_approval"
down_revision = "0040_merge_plugin_histories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_column("agent_integration_access", "require_approval")


def downgrade() -> None:
    op.add_column(
        "agent_integration_access",
        sa.Column(
            "require_approval",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )

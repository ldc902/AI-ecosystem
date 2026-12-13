"""Store per-operation write grants for shared integrations.

Revision ID: 0037_shared_plugin_permissions
Revises: 0036_agent_private_repositories
"""
from alembic import op
import sqlalchemy as sa


revision = "0037_shared_plugin_permissions"
down_revision = "0036_agent_private_repositories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_integration_access") as batch:
        batch.add_column(
            sa.Column(
                "allowed_write_operations",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("agent_integration_access") as batch:
        batch.drop_column("allowed_write_operations")

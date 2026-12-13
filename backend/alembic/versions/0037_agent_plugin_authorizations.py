"""Require explicit per-agent plugin authorization.

Revision ID: 0037_agent_plugin_authorizations
Revises: 0036_agent_private_repositories
"""
from alembic import op
import sqlalchemy as sa


revision = "0037_agent_plugin_authorizations"
down_revision = "0036_agent_private_repositories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agent_integration_access") as batch_op:
        batch_op.add_column(
            sa.Column("requested_operations", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )
        batch_op.add_column(
            sa.Column("authorization_status", sa.String(length=20), nullable=False, server_default="pending")
        )

    # Retain former implicit grants as requests for review, but revoke their authority.
    op.execute("UPDATE agent_integration_access SET requested_operations = allowed_operations")
    op.execute(
        "UPDATE agent_integration_access SET allowed_operations = '[]', allow_write = false, "
        "enabled = false, authorization_status = 'pending'"
    )


def downgrade() -> None:
    with op.batch_alter_table("agent_integration_access") as batch_op:
        batch_op.drop_column("authorization_status")
        batch_op.drop_column("requested_operations")

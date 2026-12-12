"""Track service ownership, OAuth inventory and agent access requests.

Revision ID: 0037_service_inventory_permissions
Revises: 0036_agent_private_repositories
"""
from alembic import op
import sqlalchemy as sa


revision = "0037_service_inventory_permissions"
down_revision = "0036_agent_private_repositories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("integration_connections") as batch:
        batch.add_column(sa.Column("connection_source", sa.String(length=20), nullable=False, server_default="user"))
        batch.add_column(sa.Column("created_by_agent_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("oauth_provider", sa.String(length=40), nullable=True))
        batch.create_foreign_key(
            "fk_integration_connections_created_by_agent_id_agents",
            "agents",
            ["created_by_agent_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch.create_unique_constraint(
            "uq_integration_connections_oauth_provider",
            ["oauth_provider"],
        )
        batch.create_index(
            "ix_integration_connections_created_by_agent_id",
            ["created_by_agent_id"],
        )

    op.create_table(
        "agent_integration_access_requests",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("agent_id", sa.String(length=36), sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("integration_id", sa.String(length=36), sa.ForeignKey("integration_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_operations", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("requested_write", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_agent_integration_access_requests_status_created",
        "agent_integration_access_requests",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_agent_integration_access_requests_agent_id",
        "agent_integration_access_requests",
        ["agent_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_integration_access_requests_agent_id", table_name="agent_integration_access_requests")
    op.drop_index("ix_agent_integration_access_requests_status_created", table_name="agent_integration_access_requests")
    op.drop_table("agent_integration_access_requests")
    with op.batch_alter_table("integration_connections") as batch:
        batch.drop_index("ix_integration_connections_created_by_agent_id")
        batch.drop_constraint("uq_integration_connections_oauth_provider", type_="unique")
        batch.drop_constraint("fk_integration_connections_created_by_agent_id_agents", type_="foreignkey")
        batch.drop_column("oauth_provider")
        batch.drop_column("created_by_agent_id")
        batch.drop_column("connection_source")

"""Allow auto-discovered remote MCP integrations.

Revision ID: 0013_agent_discovered_mcp
Revises: 0012_agent_integrations
"""
from alembic import op
import sqlalchemy as sa


revision = "0013_agent_discovered_mcp"
down_revision = "0012_agent_integrations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "integration_connections",
        "openapi_spec",
        existing_type=sa.JSON(),
        nullable=True,
    )
    op.add_column(
        "integration_connections",
        sa.Column("connector_type", sa.String(length=20), nullable=False, server_default="openapi"),
    )
    op.add_column(
        "integration_connections",
        sa.Column("remote_url", sa.String(length=2000), nullable=True),
    )
    op.add_column(
        "integration_connections",
        sa.Column("registry_name", sa.String(length=240), nullable=True),
    )
    op.add_column(
        "integration_connections",
        sa.Column("registry_version", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "integration_connections",
        sa.Column("remote_config", sa.JSON(), nullable=True),
    )
    op.add_column(
        "integration_connections",
        sa.Column("mcp_tools", sa.JSON(), nullable=True),
    )
    op.add_column(
        "integration_connections",
        sa.Column("connection_status", sa.String(length=30), nullable=False, server_default="connected"),
    )
    op.add_column(
        "integration_connections",
        sa.Column("last_connected_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_integration_connections_registry_name",
        "integration_connections",
        ["registry_name"],
    )


def downgrade() -> None:
    op.drop_index("ix_integration_connections_registry_name", table_name="integration_connections")
    op.drop_column("integration_connections", "last_connected_at")
    op.drop_column("integration_connections", "connection_status")
    op.drop_column("integration_connections", "mcp_tools")
    op.drop_column("integration_connections", "remote_config")
    op.drop_column("integration_connections", "registry_version")
    op.drop_column("integration_connections", "registry_name")
    op.drop_column("integration_connections", "remote_url")
    op.drop_column("integration_connections", "connector_type")
    op.alter_column(
        "integration_connections",
        "openapi_spec",
        existing_type=sa.JSON(),
        nullable=False,
    )

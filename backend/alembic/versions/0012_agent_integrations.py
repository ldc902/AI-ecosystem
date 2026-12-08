"""Add OpenAPI integrations, agent access grants, and auditable tool actions.

Revision ID: 0012_agent_integrations
Revises: 0011_unified_agent_queries
"""
from alembic import op
import sqlalchemy as sa


revision = "0012_agent_integrations"
down_revision = "0011_unified_agent_queries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integration_connections",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("base_url", sa.String(length=1000), nullable=False),
        sa.Column("openapi_spec", sa.JSON(), nullable=False),
        sa.Column("auth_type", sa.String(length=20), nullable=False, server_default="none"),
        sa.Column("credential_encrypted", sa.Text(), nullable=True),
        sa.Column("credential_header", sa.String(length=120), nullable=False, server_default="Authorization"),
        sa.Column("credential_prefix", sa.String(length=80), nullable=False, server_default="Bearer "),
        sa.Column("allow_private_network", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "agent_integration_access",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("agent_id", sa.String(length=36), sa.ForeignKey("agents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("integration_id", sa.String(length=36), sa.ForeignKey("integration_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("allowed_operations", sa.JSON(), nullable=False),
        sa.Column("allow_write", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("require_approval", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("agent_id", "integration_id", name="uq_agent_integration_access"),
    )
    op.create_index("ix_agent_integration_access_agent_id", "agent_integration_access", ["agent_id"])
    op.create_table(
        "agent_tool_actions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("agent_id", sa.String(length=36), nullable=True),
        sa.Column("agent_name", sa.String(length=120), nullable=False),
        sa.Column("integration_id", sa.String(length=36), nullable=False),
        sa.Column("integration_name", sa.String(length=120), nullable=False),
        sa.Column("tool_name", sa.String(length=160), nullable=False),
        sa.Column("operation_id", sa.String(length=160), nullable=False),
        sa.Column("http_method", sa.String(length=12), nullable=False),
        sa.Column("path", sa.String(length=1000), nullable=False),
        sa.Column("arguments", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="started"),
        sa.Column("result", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("approval_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_agent_tool_actions_status_created", "agent_tool_actions", ["status", "created_at"])
    op.create_index("ix_agent_tool_actions_run_id", "agent_tool_actions", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_tool_actions_run_id", table_name="agent_tool_actions")
    op.drop_index("ix_agent_tool_actions_status_created", table_name="agent_tool_actions")
    op.drop_table("agent_tool_actions")
    op.drop_index("ix_agent_integration_access_agent_id", table_name="agent_integration_access")
    op.drop_table("agent_integration_access")
    op.drop_table("integration_connections")

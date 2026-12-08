"""Add persistent workspace product source bundles.

Revision ID: 0014_workspace_products
Revises: 0013_agent_discovered_mcp
"""
from alembic import op
import sqlalchemy as sa


revision = "0014_workspace_products"
down_revision = "0013_agent_discovered_mcp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_products",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("files", sa.JSON(), nullable=False),
        sa.Column("created_by_agent_id", sa.String(length=36), nullable=True),
        sa.Column("created_by_agent_name", sa.String(length=120), nullable=False, server_default="Agent"),
        sa.Column("run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_workspace_products_updated_at",
        "workspace_products",
        ["updated_at"],
    )
    op.create_index(
        "ix_workspace_products_run_id",
        "workspace_products",
        ["run_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_workspace_products_run_id", table_name="workspace_products")
    op.drop_index("ix_workspace_products_updated_at", table_name="workspace_products")
    op.drop_table("workspace_products")

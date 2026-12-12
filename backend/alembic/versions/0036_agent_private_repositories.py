"""Add single-agent private workspace repositories.

Revision ID: 0036_agent_private_repositories
Revises: 0035_autonomy_schedule_idempotency
"""
from alembic import op
import sqlalchemy as sa


revision = "0036_agent_private_repositories"
down_revision = "0035_autonomy_schedule_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace_repositories",
        sa.Column("owner_agent_id", sa.String(length=36), nullable=True),
    )
    op.create_foreign_key(
        "fk_workspace_repositories_owner_agent_id_agents",
        "workspace_repositories",
        "agents",
        ["owner_agent_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_unique_constraint(
        "uq_workspace_repositories_owner_agent",
        "workspace_repositories",
        ["owner_agent_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_workspace_repositories_owner_agent",
        "workspace_repositories",
        type_="unique",
    )
    op.drop_constraint(
        "fk_workspace_repositories_owner_agent_id_agents",
        "workspace_repositories",
        type_="foreignkey",
    )
    op.drop_column("workspace_repositories", "owner_agent_id")

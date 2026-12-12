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
    # Batch mode keeps this migration compatible with SQLite test/development
    # databases as well as PostgreSQL production deployments.
    with op.batch_alter_table("workspace_repositories") as batch:
        batch.add_column(sa.Column("owner_agent_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_workspace_repositories_owner_agent_id_agents",
            "agents",
            ["owner_agent_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_unique_constraint(
            "uq_workspace_repositories_owner_agent",
            ["owner_agent_id"],
        )
        batch.create_check_constraint(
            "ck_workspace_repositories_owner_scope",
            "(scope = 'agent' AND owner_agent_id IS NOT NULL) OR "
            "(scope IN ('group', 'workspace', 'user_shared', 'ecosystem') AND owner_agent_id IS NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table("workspace_repositories") as batch:
        batch.drop_constraint(
            "ck_workspace_repositories_owner_scope",
            type_="check",
        )
        batch.drop_constraint(
            "uq_workspace_repositories_owner_agent",
            type_="unique",
        )
        batch.drop_constraint(
            "fk_workspace_repositories_owner_agent_id_agents",
            type_="foreignkey",
        )
        batch.drop_column("owner_agent_id")

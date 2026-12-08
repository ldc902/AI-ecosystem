"""Add agent-owned web research profiles.

Each agent controls whether it researches, its search budget, and its
specialist-specific research instructions.
"""
from alembic import op
import sqlalchemy as sa


revision = "0007_agent_research_profiles"
down_revision = "0006_restore_provider_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column("web_research_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "agents",
        sa.Column("max_research_searches", sa.Integer(), nullable=False, server_default="2"),
    )
    op.add_column(
        "agents",
        sa.Column("research_instructions", sa.Text(), nullable=False, server_default=""),
    )
    op.alter_column("agents", "web_research_enabled", server_default=None)
    op.alter_column("agents", "max_research_searches", server_default=None)
    op.alter_column("agents", "research_instructions", server_default=None)


def downgrade() -> None:
    op.drop_column("agents", "research_instructions")
    op.drop_column("agents", "max_research_searches")
    op.drop_column("agents", "web_research_enabled")

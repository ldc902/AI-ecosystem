"""Unify question and specialist boxes around an individual query.

Revision ID: 0011_unified_agent_queries
Revises: 0010_agent_max_tokens
"""
from alembic import op
import sqlalchemy as sa


revision = "0011_unified_agent_queries"
down_revision = "0010_agent_max_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column(
            "query",
            sa.Text(),
            nullable=False,
            server_default=sa.text("''"),
        ),
    )
    # Preserve the query previously stored only on question/start nodes.
    op.execute(
        """
        UPDATE agents
        SET query = user_question
        WHERE user_question IS NOT NULL
          AND TRIM(user_question) <> ''
        """
    )


def downgrade() -> None:
    op.drop_column("agents", "query")

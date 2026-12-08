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
    # Existing specialist records receive a role-based default so every box
    # has a usable query after the schema transition.
    op.execute(
        """
        UPDATE agents
        SET query = CASE
            WHEN user_question IS NOT NULL AND TRIM(user_question) <> ''
                THEN user_question
            ELSE
                'Use your ' || COALESCE(NULLIF(TRIM(role), ''), 'specialist')
                || ' role to perform the task described in the workflow context.'
                || CASE
                    WHEN description IS NOT NULL AND TRIM(description) <> ''
                    THEN ' Focus: ' || TRIM(description)
                    ELSE ''
                END
        END
        WHERE query IS NULL OR TRIM(query) = ''
        """
    )


def downgrade() -> None:
    op.drop_column("agents", "query")

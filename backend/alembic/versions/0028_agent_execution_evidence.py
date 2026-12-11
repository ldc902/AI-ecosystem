"""Persist independent evidence provenance and citation audits for agent steps."""

from alembic import op
import sqlalchemy as sa


revision = "0028_agent_execution_evidence"
down_revision = "0027_external_action_journal"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_executions",
        sa.Column("evidence", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )


def downgrade() -> None:
    op.drop_column("agent_executions", "evidence")

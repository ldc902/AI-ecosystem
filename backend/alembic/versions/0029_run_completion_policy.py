"""Persist deterministic run-completion policy assessments."""

from alembic import op
import sqlalchemy as sa


revision = "0029_run_completion_policy"
down_revision = "0028_agent_execution_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("policy", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )


def downgrade() -> None:
    op.drop_column("runs", "policy")

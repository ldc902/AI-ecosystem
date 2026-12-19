"""Persist the shared workflow operating mode.

Revision ID: 0050_workflow_operating_mode
Revises: 0049_income_ledger
"""
from alembic import op
import sqlalchemy as sa


revision = "0050_workflow_operating_mode"
down_revision = "0049_income_ledger"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workflow_diagrams",
        sa.Column(
            "operating_mode",
            sa.String(length=20),
            nullable=False,
            server_default="unsupervised",
        ),
    )
    # Before this column existed, the primary interactive UI always ran in
    # supervised mode. Preserve that behavior for already-saved diagrams;
    # new API/scheduled workflows still receive the unsupervised default.
    op.execute(
        "UPDATE workflow_diagrams SET operating_mode = 'supervised'"
    )


def downgrade() -> None:
    op.drop_column("workflow_diagrams", "operating_mode")

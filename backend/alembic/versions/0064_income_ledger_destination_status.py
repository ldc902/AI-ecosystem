"""Preserve the provider-reported destination state for payout events.

Revision ID: 0064_income_ledger_destination_status
Revises: 0063_income_invoice_reconciliation
"""
from alembic import op
import sqlalchemy as sa


revision = "0064_income_ledger_destination_status"
down_revision = "0063_income_invoice_reconciliation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "income_ledger_entries",
        sa.Column("destination_status", sa.String(length=24), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("income_ledger_entries", "destination_status")

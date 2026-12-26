"""Serialize concurrent payout events on the same provider transaction.

Revision ID: 0066_income_transaction_guards
Revises: 0065_income_opportunity_expiry_utc
"""
from alembic import op
import sqlalchemy as sa


revision = "0066_income_transaction_guards"
down_revision = "0065_income_opportunity_expiry_utc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "income_ledger_transaction_guards",
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("provider_transaction_id", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint(
            "provider",
            "provider_transaction_id",
            name="pk_income_ledger_transaction_guards",
        ),
    )


def downgrade() -> None:
    op.drop_table("income_ledger_transaction_guards")

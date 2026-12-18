"""Create the durable inbound income ledger.

Revision ID: 0049_income_ledger
Revises: 0048_action_replay_guard
"""
from alembic import op
import sqlalchemy as sa


revision = "0049_income_ledger"
down_revision = "0048_action_replay_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "income_ledger_entries",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("provider_event_id", sa.String(length=200), nullable=False),
        sa.Column("provider_transaction_id", sa.String(length=200), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("amount", sa.Numeric(24, 6), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("destination_reference", sa.String(length=200), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("signature_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("actual_income_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_income_ledger_positive_amount"),
        sa.UniqueConstraint("provider", "provider_event_id", name="uq_income_ledger_provider_event"),
    )
    op.create_index(
        "ix_income_ledger_status_occurred",
        "income_ledger_entries",
        ["status", "occurred_at"],
    )
    op.create_index(
        "ix_income_ledger_transaction_id",
        "income_ledger_entries",
        ["provider", "provider_transaction_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_income_ledger_transaction_id", table_name="income_ledger_entries")
    op.drop_index("ix_income_ledger_status_occurred", table_name="income_ledger_entries")
    op.drop_table("income_ledger_entries")

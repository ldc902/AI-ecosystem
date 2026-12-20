"""Allow verified income ledger events to be allocated to one invoice.

Revision ID: 0063_income_invoice_reconciliation
Revises: 0062_income_opportunity_assessments
"""
from alembic import op
import sqlalchemy as sa


revision = "0063_income_invoice_reconciliation"
down_revision = "0062_income_opportunity_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("income_ledger_entries") as batch:
        batch.add_column(sa.Column("invoice_id", sa.String(length=36), nullable=True))
        batch.add_column(
            sa.Column(
                "income_opportunity_id",
                sa.String(length=64),
                sa.ForeignKey("income_opportunity_leads.id", name="fk_income_ledger_income_opportunity", ondelete="RESTRICT"),
                nullable=True,
            )
        )
        batch.create_check_constraint(
            "ck_income_ledger_invoice_link_pair",
            "(invoice_id IS NULL AND income_opportunity_id IS NULL) OR "
            "(invoice_id IS NOT NULL AND income_opportunity_id IS NOT NULL)",
        )
        batch.create_index(
            "ix_income_ledger_invoice_link",
            ["income_opportunity_id", "invoice_id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("income_ledger_entries") as batch:
        batch.drop_index("ix_income_ledger_invoice_link")
        batch.drop_constraint("ck_income_ledger_invoice_link_pair", type_="check")
        batch.drop_column("income_opportunity_id")
        batch.drop_column("invoice_id")

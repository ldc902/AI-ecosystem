"""Connect accepted private-product pilots to the income delivery workflow.

Revision ID: 0068_workspace_product_commercial_pilots
Revises: 0067_product_validation_evidence
"""
from alembic import op
import sqlalchemy as sa

revision = "0068_workspace_product_commercial_pilots"
down_revision = "0067_product_validation_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_product_commercial_pilots",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("income_opportunity_id", sa.String(length=64), nullable=False),
        sa.Column("agreement_reference", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("buyer_segment", sa.String(length=200), nullable=False),
        sa.Column("scope_of_work", sa.Text(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=24, scale=6), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("payment_terms", sa.String(length=1000), nullable=False),
        sa.Column("milestones", sa.JSON(), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_note", sa.Text(), nullable=False),
        sa.Column("evidence_url", sa.String(length=2000), nullable=True),
        sa.Column("owner_confirmed", sa.Boolean(), nullable=False),
        sa.Column("event_source", sa.String(length=32), server_default="owner_attestation", nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_product_commercial_pilot_positive_amount"),
        sa.CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_product_commercial_pilot_currency",
        ),
        sa.ForeignKeyConstraint(["product_id"], ["workspace_products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["income_opportunity_id"], ["income_opportunity_leads.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workspace_product_commercial_pilots"),
        sa.UniqueConstraint("product_id", "agreement_reference", name="uq_product_commercial_pilot_reference"),
        sa.UniqueConstraint("income_opportunity_id", name="uq_product_commercial_pilot_income_opportunity"),
    )
    op.create_index(
        "ix_product_commercial_pilots_product_accepted",
        "workspace_product_commercial_pilots",
        ["product_id", "accepted_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_product_commercial_pilots_product_accepted",
        table_name="workspace_product_commercial_pilots",
    )
    op.drop_table("workspace_product_commercial_pilots")

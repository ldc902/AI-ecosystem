"""Add append-only owner-attested product channel performance snapshots.

Revision ID: 0069_product_channel_performance
Revises: 0068_workspace_product_commercial_pilots
"""
from alembic import op
import sqlalchemy as sa

revision = "0069_product_channel_performance"
down_revision = "0068_workspace_product_commercial_pilots"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_product_channel_performance",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("plan_id", sa.String(length=16), nullable=False),
        sa.Column("measurement_reference", sa.String(length=120), nullable=False),
        sa.Column("channel_id", sa.String(length=40), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("impressions", sa.Integer(), nullable=True),
        sa.Column("visits", sa.Integer(), nullable=True),
        sa.Column("qualified_leads", sa.Integer(), nullable=True),
        sa.Column("trials", sa.Integer(), nullable=True),
        sa.Column("reported_sales", sa.Integer(), nullable=True),
        sa.Column("spend_amount", sa.Numeric(precision=24, scale=6), nullable=True),
        sa.Column("spend_currency", sa.String(length=3), nullable=True),
        sa.Column("evidence_note", sa.Text(), nullable=False),
        sa.Column("evidence_url", sa.String(length=2000), nullable=True),
        sa.Column("owner_confirmed", sa.Boolean(), nullable=False),
        sa.Column("event_source", sa.String(length=32), server_default="owner_attestation", nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("impressions IS NULL OR impressions >= 0", name="ck_product_channel_impressions_nonnegative"),
        sa.CheckConstraint("visits IS NULL OR visits >= 0", name="ck_product_channel_visits_nonnegative"),
        sa.CheckConstraint("qualified_leads IS NULL OR qualified_leads >= 0", name="ck_product_channel_qualified_nonnegative"),
        sa.CheckConstraint("trials IS NULL OR trials >= 0", name="ck_product_channel_trials_nonnegative"),
        sa.CheckConstraint("reported_sales IS NULL OR reported_sales >= 0", name="ck_product_channel_sales_nonnegative"),
        sa.CheckConstraint("spend_amount IS NULL OR spend_amount >= 0", name="ck_product_channel_spend_nonnegative"),
        sa.CheckConstraint(
            "(spend_amount IS NULL AND spend_currency IS NULL) OR "
            "(spend_amount IS NOT NULL AND spend_currency IS NOT NULL)",
            name="ck_product_channel_spend_currency_pair",
        ),
        sa.CheckConstraint(
            "spend_currency IS NULL OR (length(spend_currency) = 3 AND spend_currency = upper(spend_currency))",
            name="ck_product_channel_currency",
        ),
        sa.CheckConstraint(
            "channel_id IN ('search_content', 'communities', 'marketplaces', 'partnerships', "
            "'referrals', 'direct_sales', 'paid_acquisition', 'integrations', 'launch_platforms')",
            name="ck_product_channel_supported_channel",
        ),
        sa.CheckConstraint("length(plan_id) = 16", name="ck_product_channel_plan_id_length"),
        sa.CheckConstraint("owner_confirmed = true", name="ck_product_channel_owner_confirmed"),
        sa.CheckConstraint("event_source = 'owner_attestation'", name="ck_product_channel_event_source"),
        sa.ForeignKeyConstraint(["product_id"], ["workspace_products.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_workspace_product_channel_performance"),
        sa.UniqueConstraint(
            "product_id",
            "measurement_reference",
            name="uq_product_channel_measurement_reference",
        ),
    )
    op.create_index(
        "ix_product_channel_performance_plan_channel_observed",
        "workspace_product_channel_performance",
        ["product_id", "plan_id", "channel_id", "observed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_product_channel_performance_plan_channel_observed",
        table_name="workspace_product_channel_performance",
    )
    op.drop_table("workspace_product_channel_performance")

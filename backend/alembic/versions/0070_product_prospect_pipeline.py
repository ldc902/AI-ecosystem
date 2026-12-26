"""Add anonymised prospect-stage history and link paid pilots to acquisition plans.

Revision ID: 0070_product_prospect_pipeline
Revises: 0069_product_channel_performance
"""
from alembic import op
import sqlalchemy as sa

revision = "0070_product_prospect_pipeline"
down_revision = "0069_product_channel_performance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace_product_commercial_pilots",
        sa.Column("prospect_reference", sa.String(length=80), nullable=True),
    )
    op.add_column(
        "workspace_product_commercial_pilots",
        sa.Column("source_plan_id", sa.String(length=16), nullable=True),
    )
    op.add_column(
        "workspace_product_commercial_pilots",
        sa.Column("source_channel_id", sa.String(length=40), nullable=True),
    )
    op.create_index(
        "uq_product_commercial_pilot_prospect_reference",
        "workspace_product_commercial_pilots",
        ["product_id", "prospect_reference"],
        unique=True,
    )
    op.create_table(
        "workspace_product_prospect_stage_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("plan_id", sa.String(length=16), nullable=False),
        sa.Column("prospect_reference", sa.String(length=80), nullable=False),
        sa.Column("event_reference", sa.String(length=120), nullable=False),
        sa.Column("channel_id", sa.String(length=40), nullable=False),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("buyer_segment", sa.String(length=200), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_note", sa.Text(), nullable=False),
        sa.Column("evidence_url", sa.String(length=2000), nullable=True),
        sa.Column("owner_confirmed", sa.Boolean(), nullable=False),
        sa.Column("event_source", sa.String(length=32), server_default="owner_attestation", nullable=False),
        sa.Column("commercial_pilot_id", sa.String(length=36), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("length(plan_id) = 16", name="ck_product_prospect_plan_id_length"),
        sa.CheckConstraint(
            "channel_id IN ('search_content', 'communities', 'marketplaces', 'partnerships', "
            "'referrals', 'direct_sales', 'paid_acquisition', 'integrations', 'launch_platforms')",
            name="ck_product_prospect_supported_channel",
        ),
        sa.CheckConstraint(
            "stage IN ('identified', 'qualified', 'demo_completed', 'proposal_prepared', "
            "'proposal_sent', 'paid_pilot_accepted', 'lost')",
            name="ck_product_prospect_supported_stage",
        ),
        sa.CheckConstraint("owner_confirmed = true", name="ck_product_prospect_owner_confirmed"),
        sa.CheckConstraint("event_source = 'owner_attestation'", name="ck_product_prospect_event_source"),
        sa.CheckConstraint(
            "(stage = 'paid_pilot_accepted' AND commercial_pilot_id IS NOT NULL) OR "
            "(stage <> 'paid_pilot_accepted' AND commercial_pilot_id IS NULL)",
            name="ck_product_prospect_accepted_pilot_link",
        ),
        sa.ForeignKeyConstraint(["product_id"], ["workspace_products.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["commercial_pilot_id"], ["workspace_product_commercial_pilots.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workspace_product_prospect_stage_events"),
        sa.UniqueConstraint("product_id", "event_reference", name="uq_product_prospect_event_reference"),
        sa.UniqueConstraint("commercial_pilot_id", name="uq_product_prospect_stage_pilot_link"),
    )
    op.create_index(
        "ix_product_prospect_history",
        "workspace_product_prospect_stage_events",
        ["product_id", "plan_id", "prospect_reference", "observed_at"],
        unique=False,
    )
    op.create_index(
        "ix_product_prospect_channel_stage",
        "workspace_product_prospect_stage_events",
        ["product_id", "plan_id", "channel_id", "stage", "observed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_product_prospect_channel_stage", table_name="workspace_product_prospect_stage_events")
    op.drop_index("ix_product_prospect_history", table_name="workspace_product_prospect_stage_events")
    op.drop_table("workspace_product_prospect_stage_events")
    op.drop_index(
        "uq_product_commercial_pilot_prospect_reference",
        table_name="workspace_product_commercial_pilots",
    )
    op.drop_column("workspace_product_commercial_pilots", "source_channel_id")
    op.drop_column("workspace_product_commercial_pilots", "source_plan_id")
    op.drop_column("workspace_product_commercial_pilots", "prospect_reference")

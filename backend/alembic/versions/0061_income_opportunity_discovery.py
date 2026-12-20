"""Create durable evidence-backed income opportunity discovery queue.

Revision ID: 0061_income_opportunity_discovery
Revises: 0060_shared_repository_file_versions
"""
from alembic import op
import sqlalchemy as sa


revision = "0061_income_opportunity_discovery"
down_revision = "0060_shared_repository_file_versions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "income_opportunity_leads",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=240), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=False, server_default="unspecified"),
        sa.Column("source_name", sa.String(length=120), nullable=False),
        sa.Column("source_url", sa.String(length=2000), nullable=False),
        sa.Column("evidence_id", sa.String(length=120), nullable=True),
        sa.Column("evidence_title", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("evidence_excerpt", sa.Text(), nullable=False, server_default=""),
        sa.Column("published_at", sa.String(length=80), nullable=True),
        sa.Column("expires_at", sa.String(length=80), nullable=True),
        sa.Column("gross_payout", sa.Numeric(24, 6), nullable=True),
        sa.Column("payout_currency", sa.String(length=8), nullable=True),
        sa.Column("estimated_hours", sa.Numeric(12, 2), nullable=True),
        sa.Column("payment_terms", sa.String(length=500), nullable=True),
        sa.Column("payment_timing", sa.String(length=200), nullable=True),
        sa.Column("eligibility", sa.String(length=500), nullable=True),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("required_capabilities", sa.JSON(), nullable=False),
        sa.Column("economics_complete", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="discovered"),
        sa.Column("actual_income_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("last_run_id", sa.String(length=36), sa.ForeignKey("runs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "gross_payout IS NULL OR gross_payout >= 0",
            name="ck_income_opportunity_nonnegative_payout",
        ),
        sa.CheckConstraint(
            "estimated_hours IS NULL OR estimated_hours > 0",
            name="ck_income_opportunity_positive_hours",
        ),
    )
    op.create_index(
        "ix_income_opportunity_status_seen",
        "income_opportunity_leads",
        ["status", "last_seen_at"],
    )
    op.create_index(
        "ix_income_opportunity_category_seen",
        "income_opportunity_leads",
        ["category", "last_seen_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_income_opportunity_category_seen", table_name="income_opportunity_leads")
    op.drop_index("ix_income_opportunity_status_seen", table_name="income_opportunity_leads")
    op.drop_table("income_opportunity_leads")

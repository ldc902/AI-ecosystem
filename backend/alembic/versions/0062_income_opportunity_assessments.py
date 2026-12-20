"""Persist evidence-backed economic assessments for income opportunities.

Revision ID: 0062_income_opportunity_assessments
Revises: 0061_income_opportunity_discovery
"""
from alembic import op
import sqlalchemy as sa


revision = "0062_income_opportunity_assessments"
down_revision = "0061_income_opportunity_discovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "income_opportunity_leads",
        sa.Column("assessment", sa.JSON(), nullable=True),
    )
    op.add_column(
        "income_opportunity_leads",
        sa.Column("assessment_evidence", sa.Text(), nullable=True),
    )
    op.add_column(
        "income_opportunity_leads",
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("income_opportunity_leads", "assessed_at")
    op.drop_column("income_opportunity_leads", "assessment_evidence")
    op.drop_column("income_opportunity_leads", "assessment")

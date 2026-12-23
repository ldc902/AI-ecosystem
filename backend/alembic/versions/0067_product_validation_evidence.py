"""Add append-only buyer-validation evidence for private workspace products.

Revision ID: 0067_product_validation_evidence
Revises: 0066_income_transaction_guards
"""
from alembic import op
import sqlalchemy as sa


revision = "0067_product_validation_evidence"
down_revision = "0066_income_transaction_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_product_validation_evidence",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("buyer_segment", sa.String(length=200), nullable=False),
        sa.Column("buyer_count", sa.Integer(), nullable=False),
        sa.Column("evidence_note", sa.Text(), nullable=False),
        sa.Column("evidence_url", sa.String(length=2000), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("owner_confirmed", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("event_source", sa.String(length=32), server_default="owner_attestation", nullable=False),
        sa.CheckConstraint("buyer_count >= 1", name="ck_product_validation_buyer_count_positive"),
        sa.CheckConstraint(
            "event_type IN ('problem_interview', 'prototype_demo', 'pricing_feedback', "
            "'pilot_interest', 'pilot_proposal', 'delivery_feedback')",
            name="ck_product_validation_event_type",
        ),
        sa.CheckConstraint(
            "outcome IN ('positive', 'neutral', 'negative', 'inconclusive')",
            name="ck_product_validation_outcome",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["workspace_products.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workspace_product_validation_evidence"),
    )
    op.create_index(
        "ix_product_validation_evidence_product_recorded",
        "workspace_product_validation_evidence",
        ["product_id", "recorded_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_product_validation_evidence_product_recorded",
        table_name="workspace_product_validation_evidence",
    )
    op.drop_table("workspace_product_validation_evidence")

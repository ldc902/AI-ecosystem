"""Persist the shared multi-agent workflow diagram.

Revision ID: 0009_saved_workflow_diagram
Revises: 0008_workflow_question_nodes
"""
from alembic import op
import sqlalchemy as sa


revision = "0009_saved_workflow_diagram"
down_revision = "0008_workflow_question_nodes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_diagrams",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("node_ids", sa.JSON(), nullable=False),
        sa.Column("positions", sa.JSON(), nullable=False),
        sa.Column("scales", sa.JSON(), nullable=False),
        sa.Column("connections", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("workflow_diagrams")

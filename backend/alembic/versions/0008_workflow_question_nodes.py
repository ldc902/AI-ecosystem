"""Add workflow node types and user-question source nodes."""
from alembic import op
import sqlalchemy as sa


revision = "0008_workflow_question_nodes"
down_revision = "0007_agent_research_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column("node_type", sa.String(length=20), nullable=False, server_default="specialist"),
    )
    op.add_column(
        "agents",
        sa.Column("user_question", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("agents", "user_question")
    op.drop_column("agents", "node_type")

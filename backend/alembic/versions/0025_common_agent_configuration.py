"""Persist one common default context for all workspace agents."""

from alembic import op
import sqlalchemy as sa


revision = "0025_common_agent_configuration"
down_revision = "0024_description_display"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_agent_configurations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "common_context",
            sa.Text(),
            nullable=False,
            server_default="",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.execute(
        sa.text(
            "INSERT INTO workspace_agent_configurations (id, common_context) "
            "VALUES ('workspace', '')"
        )
    )


def downgrade() -> None:
    op.drop_table("workspace_agent_configurations")

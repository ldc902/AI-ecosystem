"""Add default context configuration to agents."""

from alembic import op
import sqlalchemy as sa

revision = "0022_agent_default_context"
down_revision = "0021_unique_agent_names"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agents",
        sa.Column(
            "config",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("agents", "config")

"""Distinguish saved API keys from agent-only credentials."""
from alembic import op
import sqlalchemy as sa

revision = "0004_saved_api_keys"
down_revision = "0003_agent_provider_key"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("provider_keys") as batch_op:
        batch_op.add_column(
            sa.Column("is_saved", sa.Boolean(), nullable=False, server_default=sa.true())
        )


def downgrade() -> None:
    with op.batch_alter_table("provider_keys") as batch_op:
        batch_op.drop_column("is_saved")

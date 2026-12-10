"""Erase all previously saved specialist-role data."""

from alembic import op
import sqlalchemy as sa

revision = "0023_clear_legacy_agent_roles"
down_revision = "0022_agent_default_context"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Do not migrate or copy these values into config.agent. Every historical
    # specialist-role value is deliberately erased.
    op.execute(sa.text("UPDATE agents SET role = ''"))


def downgrade() -> None:
    # Historical role values are intentionally unrecoverable.
    pass

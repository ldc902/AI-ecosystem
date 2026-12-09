"""Persist resumable agent workflow checkpoints."""

from alembic import op
import sqlalchemy as sa

revision = "0019_resumable_run_checkpoints"
down_revision = "0018_service_auth_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "runs",
        sa.Column("execution_state", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("runs", "execution_state")

"""Remove private tool transcripts copied into shared workflow memory.

Revision ID: 0032_shared_workflow_memory_privacy
Revises: 0031_google_workspace_oauth
"""
from alembic import op
import sqlalchemy as sa


revision = "0032_shared_workflow_memory_privacy"
down_revision = "0031_google_workspace_oauth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Retain upstream context while removing the legacy private transcript suffix."""
    workflow_memory = sa.table(
        "workflow_memory_entries",
        sa.column("id", sa.String(length=36)),
        sa.column("context_summary", sa.Text()),
    )
    connection = op.get_bind()
    rows = connection.execute(
        sa.select(workflow_memory.c.id, workflow_memory.c.context_summary)
    ).all()
    marker = "Prior tool conversation:\n"
    for row_id, summary in rows:
        text = str(summary or "")
        marker_at = text.find(marker)
        if marker_at >= 0:
            connection.execute(
                sa.update(workflow_memory)
                .where(workflow_memory.c.id == row_id)
                .values(context_summary=text[:marker_at].rstrip())
            )


def downgrade() -> None:
    # This privacy cleanup is intentionally irreversible: do not reintroduce
    # private tool data into shared workflow memory when downgrading.
    pass

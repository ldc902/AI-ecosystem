"""Compatibility marker for databases that already applied autonomous-agent core.

Some deployed workspaces recorded this revision, although its migration source
was not present in this branch. This no-op marker lets Alembic recognize that
existing history without changing, creating, or dropping the legacy tables.
"""

revision = "0026_autonomous_agent_core"
down_revision = "0025_common_agent_configuration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

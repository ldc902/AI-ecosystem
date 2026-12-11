"""Compatibility marker for databases that already applied autonomous-agent core.

The autonomous-agent core revision exists in some deployed databases but was
not included in this repository branch. Those databases retain its tables and
data. This no-op revision restores the migration graph so Alembic can continue
with the shared-repository migration without rewriting or discarding history.

This branch does not use the legacy budget/planning tables; this marker does
not create, alter, or drop them.
"""

revision = "0026_autonomous_agent_core"
down_revision = "0025_common_agent_configuration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing deployments already have this revision recorded. Keep the
    # marker a no-op so their existing autonomous-agent tables are untouched.
    pass


def downgrade() -> None:
    # This compatibility revision owns no schema objects.
    pass

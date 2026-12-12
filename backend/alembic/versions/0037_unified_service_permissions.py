"""Compatibility marker for the historical service-permissions revision.

Older deployments applied revision 0037_unified_service_permissions. The
current unified-access migration is a sibling revision; the merge revision
joins both histories without re-running the historical schema changes.
"""

revision = "0037_unified_service_permissions"
down_revision = "0036_agent_private_repositories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Historical deployments already applied the original migration body.
    # Fresh databases use 0037_unified_service_access for the current schema.
    pass


def downgrade() -> None:
    # This compatibility marker has no independent schema changes.
    pass

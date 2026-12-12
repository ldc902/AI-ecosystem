"""Merge historical and current unified-service migration histories."""

revision = "0038_merge_unified_service_revisions"
down_revision = (
    "0037_unified_service_permissions",
    "0037_unified_service_access",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

"""Merge plugin authorization and unified service migration histories."""

revision = "0039_merge_plugin_auth_and_services"

down_revision = (
    "0037_agent_plugin_authorizations",
    "0038_merge_unified_service_revisions",
)

branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

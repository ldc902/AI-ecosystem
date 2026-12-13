"""Merge the legacy plugin/service history with shared plugin write permissions."""

revision = "0040_merge_plugin_histories"
down_revision = (
    "0039_merge_plugin_auth_and_services",
    "0037_shared_plugin_permissions",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

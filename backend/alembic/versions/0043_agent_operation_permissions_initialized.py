"""Track one-time initialization of per-agent service permission defaults."""

from alembic import op
import sqlalchemy as sa


revision = "0043_agent_perms"
down_revision = "0042_remove_agent_integration_enabled"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_integration_access",
        sa.Column(
            "permissions_initialized",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    # Existing non-GitHub grants (including explicit empty allowlists) are
    # considered intentional and must not be silently expanded.
    op.execute(
        "UPDATE agent_integration_access SET permissions_initialized = true"
    )

    # The GitHub OAuth inventory was previously invisible to the editor, so
    # its generated empty grants were never a deliberate owner choice. Allow
    # the new catalog to seed the safe read-only defaults for those rows only.
    op.execute(
        """
        UPDATE agent_integration_access
        SET permissions_initialized = false
        WHERE CAST(allowed_operations AS TEXT) = '[]'
          AND integration_id IN (
              SELECT id
              FROM integration_connections
              WHERE connector_type = 'oauth'
                AND (
                    lower(name) IN (
                        'github',
                        'github account',
                        'github repository publishing'
                    )
                    OR lower(base_url) LIKE '%oauth:github%'
                    OR lower(coalesce(remote_url, '')) LIKE '%oauth:github%'
                    OR lower(coalesce(registry_name, '')) LIKE '%oauth:github%'
                )
          )
        """
    )


def downgrade() -> None:
    op.drop_column("agent_integration_access", "permissions_initialized")

"""Re-seed empty per-agent grants for legacy GitHub OAuth connections.

Revision ID: 0044_github_permissions_seed
Revises: 0043_agent_perms
"""
from alembic import op


revision = "0044_github_permissions_seed"
down_revision = "0043_agent_perms"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing installations stored the native GitHub OAuth connection as an
    # OpenAPI IntegrationConnection. Revision 0043 only identified connector_type
    # 'oauth', so the generated empty grants on these legacy rows were marked as
    # already initialized. Re-open initialization only for empty grants on the
    # known GitHub connection; the application then enables reads and keeps
    # every mutation disabled. Non-empty or manually configured grants survive.
    op.execute(
        """
        UPDATE agent_integration_access
        SET permissions_initialized = false
        WHERE CAST(allowed_operations AS TEXT) = '[]'
          AND integration_id IN (
              SELECT id
              FROM integration_connections
              WHERE lower(trim(name)) IN (
                  'github',
                  'github account',
                  'github repository publishing'
              )
              OR lower(base_url) LIKE '%oauth:github%'
              OR lower(coalesce(remote_url, '')) LIKE '%oauth:github%'
              OR lower(coalesce(registry_name, '')) LIKE '%oauth:github%'
          )
        """
    )


def downgrade() -> None:
    # Do not rewrite saved permission selections during downgrade.
    pass

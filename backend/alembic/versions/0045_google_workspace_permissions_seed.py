"""Initialize safe read-only grants for the native Google Workspace inventory.

Revision ID: 0045_google_workspace_permissions_seed
Revises: 0044_github_permissions_seed
"""
from alembic import op


revision = "0045_google_workspace_permissions_seed"
down_revision = "0044_github_permissions_seed"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Older releases exposed a Google Workspace connection card before its
    # native operation catalogue existed. Saving its empty 0/0 editor could
    # create an initialized but empty grant. Re-open initialization only for
    # empty grants on the native OAuth connection (or its legacy empty
    # OpenAPI placeholder); ensure_workspace_agent_accesses then seeds the
    # four supported read-only actions. Non-empty/manual grants are untouched.
    op.execute(
        """
        UPDATE agent_integration_access
        SET permissions_initialized = false
        WHERE CAST(allowed_operations AS TEXT) = '[]'
          AND integration_id IN (
              SELECT id
              FROM integration_connections
              WHERE (
                  connector_type = 'oauth'
                  OR (connector_type = 'openapi' AND openapi_spec IS NULL)
              )
              AND (
                  lower(trim(name)) IN (
                      'google workspace',
                      'google workspace account'
                  )
                  OR lower(base_url) LIKE '%oauth:google%'
                  OR lower(coalesce(remote_url, '')) LIKE '%oauth:google%'
                  OR lower(coalesce(registry_name, '')) LIKE '%oauth:google%'
              )
          )
        """
    )


def downgrade() -> None:
    # Do not alter saved operation permissions during downgrade.
    pass

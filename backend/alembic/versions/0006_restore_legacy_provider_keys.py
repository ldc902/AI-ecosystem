"""Restore one provider-level credential for the initial MVP runtime.

The initial application stores one encrypted credential on providers.api_key_encrypted.
Later versions moved credentials into provider_keys. Copy the preferred current key
back to the legacy column so the initial runtime can use existing provider settings.
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_restore_provider_keys"
down_revision = "0005_custom_providers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(sa.text("""
        UPDATE providers
        SET api_key_encrypted = (
            SELECT provider_keys.api_key_encrypted
            FROM provider_keys
            WHERE provider_keys.provider_id = providers.id
            ORDER BY
                provider_keys.is_active DESC,
                provider_keys.is_saved DESC,
                provider_keys.created_at DESC
            LIMIT 1
        )
        WHERE (providers.api_key_encrypted IS NULL OR providers.api_key_encrypted = '')
          AND EXISTS (
              SELECT 1 FROM provider_keys
              WHERE provider_keys.provider_id = providers.id
          )
    """))


def downgrade() -> None:
    # Keep the provider-level credential intact; the initial runtime depends on it.
    pass

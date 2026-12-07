"""Add a provider key vault and migrate existing provider credentials."""
from datetime import datetime, timezone
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision = "0002_provider_keys"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "provider_keys",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "provider_id",
            sa.String(36),
            sa.ForeignKey("providers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("api_key_encrypted", sa.Text(), nullable=False),
        sa.Column("key_hint", sa.String(4), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_provider_keys_provider_id", "provider_keys", ["provider_id"])

    connection = op.get_bind()
    provider_rows = connection.execute(
        sa.text(
            "SELECT id, api_key_encrypted FROM providers "
            "WHERE api_key_encrypted IS NOT NULL AND api_key_encrypted <> ''"
        )
    ).mappings()

    provider_keys = sa.table(
        "provider_keys",
        sa.column("id", sa.String(36)),
        sa.column("provider_id", sa.String(36)),
        sa.column("label", sa.String(100)),
        sa.column("api_key_encrypted", sa.Text()),
        sa.column("key_hint", sa.String(4)),
        sa.column("is_active", sa.Boolean()),
        sa.column("created_at", sa.DateTime(timezone=True)),
    )
    now = datetime.now(timezone.utc)
    migrated = [
        {
            "id": str(uuid4()),
            "provider_id": row["id"],
            "label": "Migrated key",
            "api_key_encrypted": row["api_key_encrypted"],
            "key_hint": None,
            "is_active": True,
            "created_at": now,
        }
        for row in provider_rows
    ]
    if migrated:
        op.bulk_insert(provider_keys, migrated)
        connection.execute(
            sa.text("UPDATE providers SET api_key_encrypted = NULL WHERE api_key_encrypted IS NOT NULL")
        )


def downgrade() -> None:
    connection = op.get_bind()
    provider_keys = sa.table(
        "provider_keys",
        sa.column("provider_id", sa.String(36)),
        sa.column("api_key_encrypted", sa.Text()),
        sa.column("is_active", sa.Boolean()),
    )
    active_rows = connection.execute(
        sa.select(provider_keys.c.provider_id, provider_keys.c.api_key_encrypted).where(
            provider_keys.c.is_active.is_(True)
        )
    ).mappings()
    for row in active_rows:
        connection.execute(
            sa.text("UPDATE providers SET api_key_encrypted = :secret WHERE id = :provider_id"),
            {"secret": row["api_key_encrypted"], "provider_id": row["provider_id"]},
        )
    op.drop_index("ix_provider_keys_provider_id", table_name="provider_keys")
    op.drop_table("provider_keys")

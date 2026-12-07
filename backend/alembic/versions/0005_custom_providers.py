"""Distinguish built-in provider templates from user-created providers."""
from alembic import op
import sqlalchemy as sa

revision = "0005_custom_providers"
down_revision = "0004_saved_api_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("providers") as batch_op:
        batch_op.add_column(
            sa.Column("is_custom", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    # Preserve provider entries previously added manually before this flag existed.
    op.execute(
        "UPDATE providers SET is_custom = TRUE "
        "WHERE provider_type NOT IN "
        "('openai', 'groq', 'deepseek', 'ollama', 'meta', 'meta_llama', "
        "'together_ai', 'anthropic', 'custom_openai')"
    )


def downgrade() -> None:
    with op.batch_alter_table("providers") as batch_op:
        batch_op.drop_column("is_custom")

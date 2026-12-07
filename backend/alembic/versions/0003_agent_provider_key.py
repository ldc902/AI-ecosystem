"""Allow each agent to select a saved provider API key."""
from alembic import op
import sqlalchemy as sa

revision = "0003_agent_provider_key"
down_revision = "0002_provider_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("agents") as batch_op:
        batch_op.add_column(sa.Column("provider_key_id", sa.String(length=36), nullable=True))
        batch_op.create_foreign_key(
            "fk_agents_provider_key_id_provider_keys",
            "provider_keys",
            ["provider_key_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_agents_provider_key_id", ["provider_key_id"])


def downgrade() -> None:
    with op.batch_alter_table("agents") as batch_op:
        batch_op.drop_index("ix_agents_provider_key_id")
        batch_op.drop_constraint("fk_agents_provider_key_id_provider_keys", type_="foreignkey")
        batch_op.drop_column("provider_key_id")

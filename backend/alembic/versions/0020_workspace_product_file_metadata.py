"""Track creation and modification dates for individual workspace resources."""

from alembic import op
import sqlalchemy as sa

revision = "0020_workspace_product_file_metadata"
down_revision = "0019_resumable_run_checkpoints"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace_products",
        sa.Column(
            "file_metadata",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
    )


def downgrade() -> None:
    op.drop_column("workspace_products", "file_metadata")

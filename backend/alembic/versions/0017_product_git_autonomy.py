"""Add explicit product-scoped autonomous GitHub publishing grants."""

from alembic import op
import sqlalchemy as sa


revision = "0017_product_git_autonomy"
down_revision = "0016_product_git_remote"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace_products",
        sa.Column("git_auto_push_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column(
        "workspace_products",
        sa.Column("git_auto_draft_pr_enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("workspace_products", "git_auto_draft_pr_enabled")
    op.drop_column("workspace_products", "git_auto_push_enabled")

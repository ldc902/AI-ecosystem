"""Track the upstream GitHub branch for synchronized workspace products."""

from alembic import op
import sqlalchemy as sa


revision = "0016_product_git_remote"
down_revision = "0015_workspace_assets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("workspace_products", sa.Column("git_remote_repository", sa.String(length=201), nullable=True))
    op.add_column("workspace_products", sa.Column("git_remote_branch", sa.String(length=180), nullable=True))
    op.add_column("workspace_products", sa.Column("git_remote_sha", sa.String(length=40), nullable=True))
    op.add_column("workspace_products", sa.Column("git_remote_base_files", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("workspace_products", "git_remote_base_files")
    op.drop_column("workspace_products", "git_remote_sha")
    op.drop_column("workspace_products", "git_remote_branch")
    op.drop_column("workspace_products", "git_remote_repository")

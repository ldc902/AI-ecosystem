"""Store one owner-authorized Google Workspace OAuth account."""

from alembic import op
import sqlalchemy as sa


revision = "0031_google_workspace_oauth"
down_revision = "0030_workflow_shared_memory"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_oauth_accounts",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("provider", sa.String(length=40), nullable=False, unique=True),
        sa.Column("account_subject", sa.String(length=255), nullable=False),
        sa.Column("account_email", sa.String(length=320), nullable=False),
        sa.Column("granted_scopes", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("credential_encrypted", sa.Text(), nullable=False),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("connected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("workspace_oauth_accounts")

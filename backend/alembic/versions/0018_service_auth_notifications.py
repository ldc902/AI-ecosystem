"""Add durable notifications for services that require user authentication."""

from alembic import op
import sqlalchemy as sa

revision = "0018_service_auth_notifications"
down_revision = "0017_product_git_autonomy"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("service_notifications",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("service", sa.String(length=120), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=True),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("login_path", sa.String(length=500), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["run_id"], ["runs.id"], ondelete="SET NULL"),
    )
    op.create_index("ix_service_notifications_status_created", "service_notifications", ["status", "created_at"])
    op.create_index("ix_service_notifications_service_status", "service_notifications", ["service", "status"])

def downgrade() -> None:
    op.drop_index("ix_service_notifications_service_status", table_name="service_notifications")
    op.drop_index("ix_service_notifications_status_created", table_name="service_notifications")
    op.drop_table("service_notifications")

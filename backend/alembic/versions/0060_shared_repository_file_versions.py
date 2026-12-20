"""Add bounded immutable history for shared repository files.

Revision ID: 0060_shared_repository_file_versions
Revises: 0059_autonomy_sessions
"""
from alembic import op
import sqlalchemy as sa


revision = "0060_shared_repository_file_versions"
down_revision = "0059_autonomy_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workspace_repository_files",
        sa.Column("version_number", sa.Integer(), server_default="1", nullable=False),
    )
    op.create_table(
        "workspace_repository_file_versions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "repository_id",
            sa.String(length=36),
            sa.ForeignKey("workspace_repositories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("mime_type", sa.String(length=160), nullable=False, server_default="application/octet-stream"),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_type", sa.String(length=32), nullable=False, server_default="upload"),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("uploader_name", sa.String(length=180), nullable=False, server_default="Workspace user"),
        sa.Column("agent_id", sa.String(length=36), nullable=True),
        sa.Column("agent_name", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "repository_id", "path", "version_number",
            name="uq_workspace_repository_file_version",
        ),
        sa.CheckConstraint(
            "version_number >= 1",
            name="ck_workspace_repository_file_version_positive",
        ),
    )
    op.create_index(
        "ix_workspace_repository_file_versions_repository_created",
        "workspace_repository_file_versions",
        ["repository_id", "created_at"],
    )
    op.create_index(
        "ix_workspace_repository_file_versions_repository_path",
        "workspace_repository_file_versions",
        ["repository_id", "path", "version_number"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workspace_repository_file_versions_repository_path",
        table_name="workspace_repository_file_versions",
    )
    op.drop_index(
        "ix_workspace_repository_file_versions_repository_created",
        table_name="workspace_repository_file_versions",
    )
    op.drop_table("workspace_repository_file_versions")
    op.drop_column("workspace_repository_files", "version_number")

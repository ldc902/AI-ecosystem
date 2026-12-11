"""Create user and agent shared repositories for uploaded and generated files."""

from alembic import op
import sqlalchemy as sa


revision = "0027_shared_repositories"
down_revision = "0026_autonomous_agent_core"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_repositories",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("scope", sa.String(length=24), nullable=False),
        sa.Column("agent_ids", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_workspace_repositories_scope_updated",
        "workspace_repositories",
        ["scope", "updated_at"],
    )
    op.create_table(
        "workspace_repository_files",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "repository_id",
            sa.String(length=36),
            sa.ForeignKey("workspace_repositories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("path", sa.String(length=500), nullable=False),
        sa.Column("mime_type", sa.String(length=160), nullable=False, server_default="application/octet-stream"),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_type", sa.String(length=32), nullable=False, server_default="upload"),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("uploader_name", sa.String(length=180), nullable=False, server_default="Workspace user"),
        sa.Column("agent_id", sa.String(length=36), nullable=True),
        sa.Column("agent_name", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("repository_id", "path", name="uq_workspace_repository_file_path"),
    )
    op.create_index(
        "ix_workspace_repository_files_repository_created",
        "workspace_repository_files",
        ["repository_id", "created_at"],
    )
    op.execute(
        sa.text(
            "INSERT INTO workspace_repositories "
            "(id, name, description, scope, agent_ids) VALUES "
            "('user-shared-repository', 'Shared Repository', "
            "'User and agent shared files, references, media, and imported resources.', 'user_shared', '[]'), "
            "('ecosystem-shared-repository', 'Ecosystem Repository', "
            "'A common knowledge and resource repository available to every agent.', 'ecosystem', '[]')"
        )
    )
    # Copy existing generated binary assets without removing their original rows.
    op.execute(
        sa.text(
            "INSERT INTO workspace_repository_files "
            "(id, repository_id, path, mime_type, data, size_bytes, source_type, source_url, "
            "uploader_name, agent_id, agent_name, created_at, updated_at) "
            "SELECT id, 'user-shared-repository', "
            "'generated-media/' || id || '/' || name, mime_type, data, size_bytes, "
            "'agent-generated', source_url, agent_name, agent_id, agent_name, created_at, created_at "
            "FROM workspace_assets WHERE data IS NOT NULL"
        )
    )


def downgrade() -> None:
    op.drop_index("ix_workspace_repository_files_repository_created", table_name="workspace_repository_files")
    op.drop_table("workspace_repository_files")
    op.drop_index("ix_workspace_repositories_scope_updated", table_name="workspace_repositories")
    op.drop_table("workspace_repositories")

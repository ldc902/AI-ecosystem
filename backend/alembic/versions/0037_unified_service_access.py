"""Normalize legacy service-permissions databases to the unified access schema."""

from alembic import op
import sqlalchemy as sa


revision = "0037_unified_service_access"
down_revision = "0036_agent_private_repositories"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # A historical version of this migration used connection_source instead
    # of owner_type. Rename it in place so existing data and ownership survive.
    integration_columns = {
        column["name"] for column in inspector.get_columns("integration_connections")
    }
    if "connection_source" in integration_columns and "owner_type" not in integration_columns:
        with op.batch_alter_table("integration_connections") as batch_op:
            batch_op.alter_column(
                "connection_source",
                new_column_name="owner_type",
                existing_type=sa.String(length=16),
                existing_nullable=False,
                existing_server_default=sa.text("'user'"),
            )
    elif "owner_type" not in integration_columns:
        with op.batch_alter_table("integration_connections") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "owner_type",
                    sa.String(length=20),
                    nullable=False,
                    server_default="user",
                )
            )

    # The historical revision already added created_by_agent_id, its FK and
    # index. New databases at revision 0036 need those objects created here.
    inspector = sa.inspect(bind)
    integration_columns = {
        column["name"] for column in inspector.get_columns("integration_connections")
    }
    foreign_keys = inspector.get_foreign_keys("integration_connections")
    has_creator_fk = any(
        fk.get("referred_table") == "agents"
        and "created_by_agent_id" in (fk.get("constrained_columns") or [])
        for fk in foreign_keys
    )
    with op.batch_alter_table("integration_connections") as batch_op:
        if "created_by_agent_id" not in integration_columns:
            batch_op.add_column(
                sa.Column("created_by_agent_id", sa.String(length=36), nullable=True)
            )
        if not has_creator_fk:
            batch_op.create_foreign_key(
                "fk_integration_connections_created_by_agent_id_agents",
                "agents",
                ["created_by_agent_id"],
                ["id"],
                ondelete="SET NULL",
            )

    inspector = sa.inspect(bind)
    index_names = {
        index["name"] for index in inspector.get_indexes("integration_connections")
    }
    if "ix_integration_connections_created_by_agent_id" not in index_names:
        op.create_index(
            "ix_integration_connections_created_by_agent_id",
            "integration_connections",
            ["created_by_agent_id"],
        )

    access_columns = {
        column["name"] for column in sa.inspect(bind).get_columns("agent_integration_access")
    }
    if "approval_status" not in access_columns:
        op.add_column(
            "agent_integration_access",
            sa.Column(
                "approval_status",
                sa.String(length=20),
                nullable=False,
                server_default="approved",
            ),
        )

    # Preserve existing ownership labels and infer ownership for legacy MCP /
    # APIs.guru entries that predate explicit ownership metadata.
    op.execute(
        sa.text(
            "UPDATE integration_connections SET owner_type = 'agent' "
            "WHERE connector_type = 'mcp' OR registry_name LIKE 'apis.guru:%'"
        )
    )

    # Older agent-discovered connections did not always record their creator.
    # Use the earliest recorded access as the creator when available.
    op.execute(
        sa.text(
            "UPDATE integration_connections SET created_by_agent_id = ("
            "SELECT agent_id FROM agent_integration_access "
            "WHERE integration_id = integration_connections.id "
            "ORDER BY created_at ASC, id ASC LIMIT 1"
            ") WHERE owner_type = 'agent' AND created_by_agent_id IS NULL"
        )
    )

    # Legacy grants were not explicit owner approvals. Require a fresh approval
    # for user-owned connections and for agents other than the creator.
    op.execute(
        sa.text(
            "UPDATE agent_integration_access SET approval_status = 'pending', enabled = false "
            "WHERE integration_id IN ("
            "SELECT id FROM integration_connections WHERE owner_type = 'agent'"
            ") AND agent_id != ("
            "SELECT created_by_agent_id FROM integration_connections "
            "WHERE id = agent_integration_access.integration_id"
            ")"
        )
    )
    op.execute(
        sa.text(
            "UPDATE agent_integration_access SET approval_status = 'pending', enabled = false "
            "WHERE integration_id IN ("
            "SELECT id FROM integration_connections WHERE owner_type = 'user'"
            ")"
        )
    )


def downgrade() -> None:
    # The migration may have renamed a legacy column or created missing
    # metadata depending on the starting revision. A destructive downgrade
    # cannot safely infer which historical schema was present.
    raise RuntimeError(
        "Downgrade is not supported for the unified service-access compatibility migration."
    )

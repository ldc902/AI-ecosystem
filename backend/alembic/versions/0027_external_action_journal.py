"""Add idempotency and dispatch-attempt fields to external tool actions."""

from alembic import op
import sqlalchemy as sa


revision = "0027_external_action_journal"
down_revision = "0026_durable_run_leases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "agent_tool_actions",
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "agent_tool_actions",
        sa.Column("arguments_sha256", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "agent_tool_actions",
        sa.Column(
            "dispatch_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_unique_constraint(
        "uq_agent_tool_actions_run_idempotency",
        "agent_tool_actions",
        ["run_id", "idempotency_key"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_agent_tool_actions_run_idempotency",
        "agent_tool_actions",
        type_="unique",
    )
    op.drop_column("agent_tool_actions", "dispatch_attempts")
    op.drop_column("agent_tool_actions", "arguments_sha256")
    op.drop_column("agent_tool_actions", "idempotency_key")

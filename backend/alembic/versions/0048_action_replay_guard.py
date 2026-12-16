"""Persist invocation fingerprints for replay-safe external actions.

Revision ID: 0048_action_replay_guard
Revises: 0047_run_execution_leases
"""
from alembic import op
import sqlalchemy as sa


revision = "0048_action_replay_guard"
down_revision = "0047_run_execution_leases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    existing_columns = {
        column["name"]
        for column in sa.inspect(bind).get_columns("agent_tool_actions")
    }
    if "invocation_fingerprint" not in existing_columns:
        op.add_column(
            "agent_tool_actions",
            sa.Column("invocation_fingerprint", sa.String(length=64), nullable=True),
        )

    index_name = "uq_agent_tool_actions_run_agent_invocation"
    expected_columns = ["run_id", "agent_id", "invocation_fingerprint"]
    indexes = {
        index["name"]: index
        for index in sa.inspect(bind).get_indexes("agent_tool_actions")
    }
    existing_index = indexes.get(index_name)
    if existing_index is None:
        op.create_index(
            index_name,
            "agent_tool_actions",
            expected_columns,
            unique=True,
        )
    elif (
        list(existing_index.get("column_names") or []) != expected_columns
        or not existing_index.get("unique")
    ):
        raise RuntimeError(
            f"Existing {index_name} index has unexpected definition: {existing_index!r}."
        )


def downgrade() -> None:
    op.drop_index(
        "uq_agent_tool_actions_run_agent_invocation",
        table_name="agent_tool_actions",
    )
    op.drop_column("agent_tool_actions", "invocation_fingerprint")

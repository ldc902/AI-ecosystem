"""Associate workflow runs with their durable sessions.

Revision ID: 0058_run_session_history
Revises: 0057_workflow_sessions
"""
import json
import re

from alembic import op
import sqlalchemy as sa


revision = "0058_run_session_history"
down_revision = "0057_workflow_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("session_id", sa.String(length=128), nullable=True))
    run_table = sa.table(
        "runs",
        sa.column("id", sa.String(length=36)),
        sa.column("execution_state", sa.JSON()),
        sa.column("session_id", sa.String(length=128)),
    )
    connection = op.get_bind()
    rows = list(connection.execute(
        sa.select(run_table.c.id, run_table.c.execution_state)
        .where(run_table.c.execution_state.is_not(None))
    ).mappings())
    for row in rows:
        state = row["execution_state"]
        if isinstance(state, str):
            try:
                state = json.loads(state)
            except (TypeError, ValueError):
                continue
        request = state.get("request") if isinstance(state, dict) else None
        session_id = request.get("session_id") if isinstance(request, dict) else None
        if isinstance(session_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", session_id):
            connection.execute(
                run_table.update()
                .where(run_table.c.id == row["id"])
                .values(session_id=session_id)
            )
    op.create_index("ix_runs_session_created_at", "runs", ["session_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_runs_session_created_at", table_name="runs")
    op.drop_column("runs", "session_id")

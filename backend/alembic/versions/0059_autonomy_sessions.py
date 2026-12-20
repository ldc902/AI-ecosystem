"""Give every recurring workflow objective its own durable memory session.

Revision ID: 0059_autonomy_sessions
Revises: 0058_run_session_history
"""
import json

from alembic import op
import sqlalchemy as sa


revision = "0059_autonomy_sessions"
down_revision = "0058_run_session_history"
branch_labels = None
depends_on = None


def _json_object(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def upgrade() -> None:
    op.add_column(
        "agent_autonomy_schedules",
        sa.Column("session_id", sa.String(length=128), nullable=True),
    )
    op.create_index(
        "ix_agent_autonomy_schedules_session_id",
        "agent_autonomy_schedules",
        ["session_id"],
    )

    schedules = sa.table(
        "agent_autonomy_schedules",
        sa.column("id", sa.String(length=36)),
        sa.column("session_id", sa.String(length=128)),
        sa.column("name", sa.String(length=120)),
        sa.column("workflow_request", sa.JSON()),
        sa.column("last_run_id", sa.String(length=36)),
        sa.column("last_run_at", sa.DateTime(timezone=True)),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    runs = sa.table(
        "runs",
        sa.column("id", sa.String(length=36)),
        sa.column("session_id", sa.String(length=128)),
    )
    sessions = sa.table(
        "workflow_sessions",
        sa.column("id", sa.String(length=128)),
        sa.column("name", sa.String(length=180)),
        sa.column("archived", sa.Boolean()),
        sa.column("agent_ids", sa.JSON()),
        sa.column("run_count", sa.Integer()),
        sa.column("last_run_id", sa.String(length=36)),
        sa.column("last_run_at", sa.DateTime(timezone=True)),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    connection = op.get_bind()
    rows = list(connection.execute(
        sa.select(
            schedules.c.id,
            schedules.c.name,
            schedules.c.workflow_request,
            schedules.c.last_run_id,
            schedules.c.last_run_at,
            schedules.c.created_at,
            schedules.c.updated_at,
        )
    ).mappings())

    for row in rows:
        session_id = f"autonomy-{row['id']}"
        request = _json_object(row["workflow_request"])
        raw_agent_ids = request.get("agent_ids", [])
        agent_ids = list(dict.fromkeys(
            item for item in raw_agent_ids if isinstance(item, str) and item
        )) if isinstance(raw_agent_ids, list) else []
        last_run_id = row["last_run_id"]
        run_count = 0
        if last_run_id is not None:
            updated = connection.execute(
                runs.update()
                .where(runs.c.id == last_run_id)
                .values(session_id=session_id)
            )
            run_count = 1 if updated.rowcount else 0

        connection.execute(
            schedules.update()
            .where(schedules.c.id == row["id"])
            .values(session_id=session_id)
        )
        existing = connection.execute(
            sa.select(sessions.c.id).where(sessions.c.id == session_id)
        ).first()
        if existing is None:
            created_at = row["created_at"] or sa.func.current_timestamp()
            updated_at = row["updated_at"] or created_at
            connection.execute(sessions.insert().values(
                id=session_id,
                name=str(row["name"] or "Recurring objective")[:180],
                archived=False,
                agent_ids=agent_ids,
                run_count=run_count,
                last_run_id=last_run_id if run_count else None,
                last_run_at=row["last_run_at"] if run_count else None,
                created_at=created_at,
                updated_at=updated_at,
            ))


def downgrade() -> None:
    op.drop_index(
        "ix_agent_autonomy_schedules_session_id",
        table_name="agent_autonomy_schedules",
    )
    op.drop_column("agent_autonomy_schedules", "session_id")

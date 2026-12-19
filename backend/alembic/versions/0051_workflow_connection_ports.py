"""Backfill explicit directional ports on saved workflow graph edges.

Revision ID: 0051_workflow_connection_ports
Revises: 0050_workflow_operating_mode
"""
from alembic import op
import sqlalchemy as sa


revision = "0051_workflow_connection_ports"
down_revision = "0050_workflow_operating_mode"
branch_labels = None
depends_on = None


def _rewrite_connections(bind, diagram_table, *, strip_ports: bool = False) -> None:
    rows = bind.execute(
        sa.select(diagram_table.c.id, diagram_table.c.connections)
    ).mappings()
    for row in rows:
        current = row["connections"]
        if not isinstance(current, list):
            continue
        normalized = []
        changed = False
        for edge in current:
            if not isinstance(edge, dict) or not edge.get("source_id") or not edge.get("target_id"):
                normalized.append(edge)
                continue
            updated = dict(edge)
            if strip_ports:
                changed = changed or "source_port" in updated or "target_port" in updated
                updated.pop("source_port", None)
                updated.pop("target_port", None)
            else:
                if updated.get("source_port") != "output" or updated.get("target_port") != "input":
                    changed = True
                # Before typed ports existed, every diagram connection meant
                # producer output -> recipient input. Normalize legacy rows to
                # that only supported direction.
                updated["source_port"] = "output"
                updated["target_port"] = "input"
            normalized.append(updated)
        if changed:
            bind.execute(
                diagram_table.update()
                .where(diagram_table.c.id == row["id"])
                .values(connections=normalized)
            )


def upgrade() -> None:
    bind = op.get_bind()
    diagram_table = sa.table(
        "workflow_diagrams",
        sa.column("id", sa.String(length=36)),
        sa.column("connections", sa.JSON()),
    )
    _rewrite_connections(bind, diagram_table)


def downgrade() -> None:
    bind = op.get_bind()
    diagram_table = sa.table(
        "workflow_diagrams",
        sa.column("id", sa.String(length=36)),
        sa.column("connections", sa.JSON()),
    )
    _rewrite_connections(bind, diagram_table, strip_ports=True)

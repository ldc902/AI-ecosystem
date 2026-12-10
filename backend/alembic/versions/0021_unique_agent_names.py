"""Require unique agent names regardless of capitalization or surrounding spaces."""

from alembic import op
import sqlalchemy as sa

revision = "0021_unique_agent_names"
down_revision = "0020_resource_file_dates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    agents = connection.execute(
        sa.text("SELECT id, name FROM agents ORDER BY created_at ASC, id ASC")
    ).mappings().all()

    used_names: set[str] = set()
    for agent in agents:
        original_name = str(agent["name"] or "")
        base_name = " ".join(original_name.split()) or "Agent"
        candidate = base_name
        suffix_number = 2
        while candidate.lower() in used_names:
            suffix = f" ({suffix_number})"
            candidate = f"{base_name[:120 - len(suffix)].rstrip()}{suffix}"
            suffix_number += 1

        if candidate != original_name:
            connection.execute(
                sa.text("UPDATE agents SET name = :name WHERE id = :id"),
                {"name": candidate, "id": agent["id"]},
            )
        used_names.add(candidate.lower())

    op.create_index(
        "uq_agents_name_normalized",
        "agents",
        [sa.text("lower(trim(name))")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("uq_agents_name_normalized", table_name="agents")

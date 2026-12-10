"""Erase all previously saved specialist-role data."""

from alembic import op
import sqlalchemy as sa


revision = "0023_clear_legacy_agent_roles"
down_revision = "0022_agent_default_context"
branch_labels = None
depends_on = None


LEGACY_QUERY_PREFIX = "Use your "
LEGACY_QUERY_SUFFIX = " role to perform the task described in the workflow context."
NEUTRAL_QUERY = "Perform the task described in the workflow context."
LEGACY_PROMPT_PREFIX = "You are an AI agent whose specialist role is: "
NEUTRAL_PROMPT = (
    "You are an AI agent responsible for carrying out the task "
    "configured in this workflow box."
)


def clear_legacy_role_data(connection) -> None:
    # Do not migrate or copy these values into config.agent. Erase every
    # specialist-role column value and keep new legacy-column writes blank.
    connection.execute(sa.text("UPDATE agents SET role = ''"))

    # Older versions also generated their default system prompt and fallback
    # query from this field. Scrub only those exact generated templates so
    # old role text cannot continue to influence model context.
    agents = connection.execute(
        sa.text("SELECT id, query, system_prompt FROM agents")
    ).mappings().all()
    for agent in agents:
        query = str(agent["query"] or "")
        system_prompt = str(agent["system_prompt"] or "")
        updates = {}

        if query.startswith(LEGACY_QUERY_PREFIX) and LEGACY_QUERY_SUFFIX in query:
            suffix_index = query.find(LEGACY_QUERY_SUFFIX) + len(LEGACY_QUERY_SUFFIX)
            updates["query"] = NEUTRAL_QUERY + query[suffix_index:]

        if system_prompt.startswith(LEGACY_PROMPT_PREFIX):
            lines = system_prompt.splitlines()
            lines[0] = NEUTRAL_PROMPT
            updates["system_prompt"] = "\n".join(lines)

        if updates:
            assignments = ", ".join(f"{key} = :{key}" for key in updates)
            connection.execute(
                sa.text(f"UPDATE agents SET {assignments} WHERE id = :id"),
                {**updates, "id": agent["id"]},
            )


def upgrade() -> None:
    clear_legacy_role_data(op.get_bind())

def downgrade() -> None:
    # Historical specialist-role data is intentionally unrecoverable.
    pass

from datetime import datetime, timezone

from app.schemas import AgentConfig, AgentCreate, AgentOut, AgentUpdate


def test_new_agents_can_be_created_without_a_specialist_role():
    payload = AgentCreate(
        name="Context Agent",
        description="",
        query="Review the supplied material.",
        model="ollama/qwen3:1.7b",
        system_prompt="You are a careful agent.",
    )

    assert payload.config == AgentConfig(agent="")
    assert payload.model_dump()["config"] == {"agent": ""}


def test_agent_description_is_optional_and_fallback_uses_only_config_agent():
    payload = AgentCreate(
        name="Context Agent",
        description="Display-only agent label",
        config={"agent": "Use approved research assumptions."},
        model="ollama/qwen3:1.7b",
        system_prompt="You are a careful agent.",
        role="Do not reuse this historical specialist role",
    )

    assert payload.description == "Display-only agent label"
    assert payload.query == (
        "Perform the task described in the workflow context. "
        "Focus: Use approved research assumptions."
    )
    assert "Display-only agent label" not in payload.query

    omitted_description = AgentCreate(
        name="No description",
        model="ollama/qwen3:1.7b",
        system_prompt="You are a careful agent.",
    )
    assert omitted_description.description == ""
    assert omitted_description.query == (
        "Perform the task described in the workflow context."
    )


def test_config_agent_is_trimmed_and_round_trips_through_update_schema():
    payload = AgentUpdate(config={"agent": "  Use the supplied glossary.  "})

    assert payload.config is not None
    assert payload.config.agent == "Use the supplied glossary."
    assert payload.model_dump(exclude_unset=True)["config"] == {
        "agent": "Use the supplied glossary."
    }


def test_agent_output_backfills_an_empty_context_for_legacy_rows():
    result = AgentOut.model_validate(
        {
            "id": "agent-1",
            "name": "Legacy agent",
            "description": "",
            "query": "Review the document.",
            "model": "ollama/qwen3:1.7b",
            "system_prompt": "You are a careful agent.",
            "max_tokens": 1200,
            "web_research_enabled": False,
            "max_research_searches": 2,
            "research_instructions": "",
            "config": {},
            "enabled": True,
            "created_at": datetime(2026, 12, 11, tzinfo=timezone.utc),
        }
    )

    assert result.config.agent == ""
    assert "role" not in result.model_dump()


def test_specialist_role_is_not_part_of_any_agent_api_schema():
    assert "role" not in AgentCreate.model_fields
    assert "role" not in AgentUpdate.model_fields
    assert "role" not in AgentOut.model_fields


def test_default_context_is_optional_when_omitted_or_empty():
    omitted = AgentCreate(
        name="No context agent",
        model="ollama/qwen3:1.7b",
        system_prompt="You are a careful agent.",
    )
    empty = AgentCreate(
        name="Empty context agent",
        model="ollama/qwen3:1.7b",
        system_prompt="You are a careful agent.",
        config={},
    )

    assert omitted.config.agent == ""
    assert empty.config.agent == ""


def test_legacy_specialist_role_data_is_erased_without_populating_default_context():
    import importlib.util
    from pathlib import Path

    from sqlalchemy import create_engine, text

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0023_clear_legacy_agent_roles.py"
    )
    spec = importlib.util.spec_from_file_location(
        "clear_legacy_agent_roles_migration", migration_path
    )
    migration = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE agents (id TEXT PRIMARY KEY, role TEXT NOT NULL, "
            "query TEXT NOT NULL, system_prompt TEXT NOT NULL)"
        ))
        connection.execute(
            text(
                "INSERT INTO agents (id, role, query, system_prompt) "
                "VALUES (:id, :role, :query, :system_prompt)"
            ),
            [
                {
                    "id": "generated",
                    "role": "Financial analyst",
                    "query": (
                        "Use your Financial analyst role to perform the task "
                        "described in the workflow context. Focus: quarterly reporting"
                    ),
                    "system_prompt": (
                        "You are an AI agent whose specialist role is: Financial analyst.\n\n"
                        "Use this box query as your task."
                    ),
                },
                {
                    "id": "custom",
                    "role": "Legacy specialist",
                    "query": "Explicit task supplied by the user.",
                    "system_prompt": "A custom agent instruction.",
                },
            ],
        )

        migration.clear_legacy_role_data(connection)

        rows = connection.execute(
            text(
                "SELECT id, role, query, system_prompt FROM agents ORDER BY id"
            )
        ).mappings().all()

    rows_by_id = {row["id"]: row for row in rows}
    generated = rows_by_id["generated"]
    custom = rows_by_id["custom"]

    assert generated["role"] == ""
    assert generated["query"] == (
        "Perform the task described in the workflow context. Focus: quarterly reporting"
    )
    assert generated["system_prompt"].startswith(
        "You are an AI agent responsible for carrying out the task configured in this workflow box."
    )
    assert "Financial analyst" not in generated["system_prompt"]
    assert custom["role"] == ""
    assert custom["query"] == "Explicit task supplied by the user."
    assert custom["system_prompt"] == "A custom agent instruction."
    engine.dispose()



def test_legacy_description_is_removed_from_generated_prompt_and_fallback():
    import importlib.util
    import json
    from pathlib import Path

    from sqlalchemy import create_engine, text

    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic"
        / "versions"
        / "0024_description_display_only.py"
    )
    spec = importlib.util.spec_from_file_location(
        "description_display_only_migration", migration_path
    )
    migration = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite://")
    generated_prompt = "\\n\\n".join([
        migration.GENERATED_PROMPT_INTRO,
        "Your remit: Old display-only description",
        migration.GENERATED_QUERY_INSTRUCTIONS,
        migration.GENERATED_ANSWER_INSTRUCTIONS,
    ])
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE agents (id TEXT PRIMARY KEY, query TEXT NOT NULL, "
            "system_prompt TEXT NOT NULL, config TEXT)"
        ))
        connection.execute(
            text(
                "INSERT INTO agents (id, query, system_prompt, config) "
                "VALUES (:id, :query, :system_prompt, :config)"
            ),
            [
                {
                    "id": "generated",
                    "query": (
                        "Perform the task described in the workflow context. "
                        "Focus: Old display-only description"
                    ),
                    "system_prompt": generated_prompt,
                    "config": json.dumps({"agent": "Use configured context."}),
                },
                {
                    "id": "custom",
                    "query": "Explicit user-authored task.",
                    "system_prompt": "A custom prompt mentioning a remit.",
                    "config": json.dumps({"agent": ""}),
                },
            ],
        )

        migration.clear_legacy_description_influence(connection)
        rows = connection.execute(
            text("SELECT id, query, system_prompt FROM agents ORDER BY id")
        ).mappings().all()

    rows_by_id = {row["id"]: row for row in rows}
    generated = rows_by_id["generated"]
    custom = rows_by_id["custom"]
    assert generated["query"] == (
        "Perform the task described in the workflow context. "
        "Focus: Use configured context."
    )
    assert "Old display-only description" not in generated["query"]
    assert "Your remit:" not in generated["system_prompt"]
    assert migration.GENERATED_QUERY_INSTRUCTIONS in generated["system_prompt"]
    assert custom["query"] == "Explicit user-authored task."
    assert custom["system_prompt"] == "A custom prompt mentioning a remit."
    engine.dispose()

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


def test_new_agent_query_fallback_does_not_invent_a_specialist_role():
    payload = AgentCreate(
        name="Context Agent",
        description="",
        model="ollama/qwen3:1.7b",
        system_prompt="You are a careful agent.",
        role="Do not reuse this historical specialist role",
    )

    assert payload.query == "Perform the task described in the workflow context."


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

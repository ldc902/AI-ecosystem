from types import SimpleNamespace

import pytest

from app.agent_runtime_snapshot import (
    apply_agent_runtime_snapshot,
    build_agent_runtime_snapshot,
    validate_agent_runtime_snapshot,
)


def _agent(agent_id="agent-a", parent_agent_id=None):
    return SimpleNamespace(
        id=agent_id,
        parent_agent_id=parent_agent_id,
        name="Research agent",
        description="Find and validate current evidence.",
        query="Research the current market.",
        model="openai/gpt",
        system_prompt="You are a careful research specialist.",
        max_tokens=1200,
        node_type="specialist",
        user_question=None,
        web_research_enabled=True,
        max_research_searches=3,
        research_instructions="Prefer primary sources.",
        config={"temperature": 0.2, "labels": ["market"]},
        enabled=True,
    )


def test_agent_runtime_snapshot_is_stable_and_captures_only_execution_configuration():
    first = _agent("agent-a")
    second = _agent("agent-b", parent_agent_id="agent-a")
    left = build_agent_runtime_snapshot(
        [first, second], workspace_common_context="Use the company style guide."
    )
    right = build_agent_runtime_snapshot(
        [second, first], workspace_common_context="Use the company style guide."
    )

    assert left == right
    payload = validate_agent_runtime_snapshot(
        left, expected_agent_ids=["agent-a", "agent-b"]
    )
    assert payload["workspace_common_context"] == "Use the company style guide."
    assert [item["agent_id"] for item in payload["agents"]] == ["agent-a", "agent-b"]
    assert "enabled" not in payload["agents"][0]["runtime"]
    assert "parent_agent_id" not in payload["agents"][0]["runtime"]


def test_agent_runtime_snapshot_rejects_tampering_and_participant_drift():
    snapshot = build_agent_runtime_snapshot([_agent()])
    tampered = {
        **snapshot,
        "payload": {
            **snapshot["payload"],
            "agents": [{
                **snapshot["payload"]["agents"][0],
                "runtime": {
                    **snapshot["payload"]["agents"][0]["runtime"],
                    "query": "Replace the original task.",
                },
            }],
        },
    }
    with pytest.raises(ValueError, match="integrity"):
        validate_agent_runtime_snapshot(tampered, expected_agent_ids=["agent-a"])

    with pytest.raises(ValueError, match="participants"):
        validate_agent_runtime_snapshot(
            snapshot, expected_agent_ids=["agent-a", "agent-b"]
        )


def test_apply_agent_runtime_snapshot_restores_config_without_restoring_authorization_state():
    source = _agent()
    snapshot = build_agent_runtime_snapshot([source])
    payload = validate_agent_runtime_snapshot(
        snapshot, expected_agent_ids=["agent-a"]
    )
    entry = payload["agents"][0]

    current = _agent()
    current.name = "Renamed while paused"
    current.query = "Changed task"
    current.model = "anthropic/other"
    current.enabled = True
    apply_agent_runtime_snapshot(current, entry)

    assert current.name == "Research agent"
    assert current.query == "Research the current market."
    assert current.model == "openai/gpt"
    assert current.enabled is True

    current.config["labels"].append("mutated")
    assert source.config["labels"] == ["market"]


def test_agent_runtime_snapshot_rejects_parent_identity_changes():
    snapshot = build_agent_runtime_snapshot([
        _agent("child-agent", parent_agent_id="original-parent")
    ])
    payload = validate_agent_runtime_snapshot(
        snapshot, expected_agent_ids=["child-agent"]
    )
    child = _agent("child-agent", parent_agent_id="different-parent")

    with pytest.raises(ValueError, match="parent identity"):
        apply_agent_runtime_snapshot(child, payload["agents"][0])


def test_agent_runtime_snapshot_rejects_non_json_or_invalid_agent_values():
    invalid = _agent()
    invalid.config = {"cost": float("nan")}
    with pytest.raises(ValueError, match="valid JSON"):
        build_agent_runtime_snapshot([invalid])

    invalid = _agent()
    invalid.max_tokens = True
    with pytest.raises(ValueError, match="integer"):
        build_agent_runtime_snapshot([invalid])



def test_queued_workflow_persists_agent_and_workspace_context_snapshots():
    import asyncio

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.main import _queue_workflow_run
    from app.models import Agent, Base, WorkspaceAgentConfiguration
    from app.schemas import RunCreate

    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            agent = Agent(
                id="queued-agent",
                name="Queued researcher",
                query="Research the original assigned question.",
                model="openai/gpt-4o-mini",
                system_prompt="You are a careful research agent.",
                max_tokens=1400,
                research_instructions="Use official sources first.",
            )
            session.add(agent)
            session.add(WorkspaceAgentConfiguration(
                id="workspace",
                common_context="Use the organisation's approved terminology.",
            ))
            await session.flush()

            run = await _queue_workflow_run(
                session,
                RunCreate(agent_ids=[agent.id]),
                commit=False,
            )
            await session.flush()

            snapshot = validate_agent_runtime_snapshot(
                run.execution_state["agent_runtime_snapshot"],
                expected_agent_ids=[agent.id],
            )
            assert snapshot["workspace_common_context"] == (
                "Use the organisation's approved terminology."
            )
            saved = snapshot["agents"][0]["runtime"]
            assert saved["query"] == "Research the original assigned question."
            assert saved["model"] == "openai/gpt-4o-mini"
            assert saved["max_tokens"] == 1400

            # Later edits must not mutate the independently persisted snapshot.
            agent.query = "A different task added after queueing."
            agent.model = "anthropic/another-model"
            await session.flush()
            assert run.execution_state["agent_runtime_snapshot"]["payload"]["agents"][0][
                "runtime"
            ]["query"] == "Research the original assigned question."

            await session.commit()
            session.expunge(run)
            persisted = await session.get(type(run), run.id)
            assert persisted.execution_state["agent_runtime_snapshot"] == (
                run.execution_state["agent_runtime_snapshot"]
            )

        await engine.dispose()

    asyncio.run(scenario())


def test_transient_sqlalchemy_agent_uses_the_declared_database_defaults():
    from app.models import Agent

    agent = Agent(
        id="transient-agent",
        name="Transient agent",
        query="Complete the saved task.",
        model="openai/gpt-4o-mini",
        system_prompt="You are a reliable autonomous agent.",
        web_research_enabled=False,
    )

    snapshot = build_agent_runtime_snapshot([agent])
    payload = validate_agent_runtime_snapshot(
        snapshot, expected_agent_ids=["transient-agent"]
    )
    runtime = payload["agents"][0]["runtime"]

    assert runtime["max_tokens"] == 1200
    assert runtime["node_type"] == "specialist"
    assert runtime["web_research_enabled"] is False
    assert runtime["max_research_searches"] == 2
    assert runtime["config"] == {"agent": ""}

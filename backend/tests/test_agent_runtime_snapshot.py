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

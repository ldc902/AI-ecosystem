import json
from types import SimpleNamespace

import pytest

from app.agent_core import (
    AgentExecutionGraph,
    AgentExecutionSnapshot,
    ExecutionSnapshotError,
    BudgetExceeded,
    BudgetStateInvalid,
    RunBudget,
    SemanticReviewBudget,
    assess_output_evidence,
    assess_run_policy,
    assess_semantic_claim_review,
    build_semantic_review_input,
    build_consensus_instructions,
)


def test_graph_orders_agents_stably_and_tracks_fan_in():
    graph = AgentExecutionGraph.build(
        ["brief", "research", "review", "synthesis"],
        [("brief", "research"), ("brief", "review"),
         ("research", "synthesis"), ("review", "synthesis")],
    )

    assert graph.order == ("brief", "research", "review", "synthesis")
    assert graph.sources == ("brief",)
    assert graph.incoming["synthesis"] == ("research", "review")
    assert graph.outgoing["brief"] == ("research", "review")


def test_graph_keeps_independent_sources_in_request_order():
    graph = AgentExecutionGraph.build(
        ["third", "first", "second"],
        [],
    )

    assert graph.order == ("third", "first", "second")
    assert graph.sources == ("third", "first", "second")


@pytest.mark.parametrize(
    ("ids", "edges", "message"),
    [
        (["a", "b"], [("a", "missing")], "included in this workflow"),
        (["a"], [("a", "a")], "cannot connect to itself"),
        (["a", "b"], [("a", "b"), ("a", "b")], "Duplicate arrows"),
        (["a", "b"], [("a", "b"), ("b", "a")], "cannot contain a cycle"),
        (["a", "a"], [], "only appear once"),
    ],
)
def test_graph_rejects_invalid_edges_and_cycles(ids, edges, message):
    with pytest.raises(ValueError, match=message):
        AgentExecutionGraph.build(ids, edges)


def _agents():
    return [
        SimpleNamespace(max_tokens=1000, max_research_searches=2),
        SimpleNamespace(max_tokens=2000, max_research_searches=4),
    ]


def test_run_budget_reserves_model_output_and_tracks_usage():
    budget = RunBudget.for_agents(_agents())
    budget.reserve_model_call(512)
    budget.consume_research_search()
    budget.consume_tool_call()

    state = budget.to_state()
    restored = RunBudget.from_state(state, _agents())

    assert restored.to_state() == state
    assert restored.summary()["model_calls_remaining"] == budget.max_model_calls - 1
    assert restored.summary()["reserved_output_tokens_remaining"] == budget.max_output_tokens - 512
    assert restored.summary()["research_searches_remaining"] == budget.max_research_searches - 1
    assert restored.summary()["tool_calls_remaining"] == budget.max_tool_calls - 1


def test_run_budget_rejects_exhaustion_without_mutating_usage():
    model_limited = RunBudget(
        max_model_calls=1,
        max_output_tokens=1024,
        max_research_searches=1,
        max_tool_calls=1,
    )
    model_limited.reserve_model_call(128)
    with pytest.raises(BudgetExceeded, match="model-call"):
        model_limited.reserve_model_call(1)
    assert model_limited.model_calls == 1

    token_limited = RunBudget(
        max_model_calls=2,
        max_output_tokens=128,
        max_research_searches=1,
        max_tool_calls=1,
    )
    token_limited.reserve_model_call(128)
    with pytest.raises(BudgetExceeded, match="output-token"):
        token_limited.reserve_model_call(1)

    assert token_limited.model_calls == 1
    assert token_limited.reserved_output_tokens == 128


def test_restored_run_budget_cannot_expand_policy_limits():
    agents = _agents()
    defaults = RunBudget.for_agents(agents)
    restored = RunBudget.from_state(
        {
            **defaults.to_state(),
            "max_model_calls": defaults.max_model_calls * 10,
            "max_output_tokens": defaults.max_output_tokens * 10,
            "max_tool_calls": defaults.max_tool_calls * 10,
            "max_research_searches": defaults.max_research_searches * 10,
        },
        agents,
    )

    assert restored.max_model_calls == defaults.max_model_calls
    assert restored.max_output_tokens == defaults.max_output_tokens
    assert restored.max_tool_calls == defaults.max_tool_calls
    assert restored.max_research_searches == defaults.max_research_searches


def test_consensus_contract_requires_disagreement_and_confidence_reporting():
    prompt = build_consensus_instructions(["Researcher", "Reviewer"])

    assert "points of agreement" in prompt
    assert "Do not force agreement" in prompt
    assert "confidence level" in prompt
    assert "Researcher, Reviewer" in prompt
    assert "exact source IDs" in prompt
    assert "unsupported assertions" in prompt
    assert "unresolved dissent" in prompt

@pytest.mark.parametrize(
    ("counter", "remaining_key"),
    [
        ("model_calls", "model_calls_remaining"),
        ("reserved_output_tokens", "reserved_output_tokens_remaining"),
        ("research_searches", "research_searches_remaining"),
        ("tool_calls", "tool_calls_remaining"),
    ],
)
@pytest.mark.parametrize("invalid_usage", [-1, "not-an-integer", None, True])
def test_restored_run_budget_fails_closed_on_invalid_usage_counters(
    counter, remaining_key, invalid_usage
):
    agents = _agents()
    state = RunBudget.for_agents(agents).to_state()
    state[counter] = invalid_usage

    restored = RunBudget.from_state(state, agents)

    assert restored.summary()[remaining_key] == 0


@pytest.mark.parametrize(
    ("counter", "remaining_key"),
    [
        ("model_calls", "model_calls_remaining"),
        ("reserved_output_tokens", "reserved_output_tokens_remaining"),
        ("research_searches", "research_searches_remaining"),
        ("tool_calls", "tool_calls_remaining"),
    ],
)
def test_restored_run_budget_fails_closed_when_usage_counter_is_missing(
    counter, remaining_key
):
    agents = _agents()
    state = RunBudget.for_agents(agents).to_state()
    del state[counter]

    restored = RunBudget.from_state(state, agents)

    assert restored.summary()[remaining_key] == 0



def _snapshot_agent():
    return SimpleNamespace(
        id="agent-1",
        name="Researcher",
        role="Research specialist",
        description="Checks evidence.",
        query="Research current battery recycling methods.",
        user_question=None,
        model="openai/gpt-test",
        system_prompt="Use evidence and state uncertainty.",
        max_tokens=900,
        node_type="specialist",
        web_research_enabled=True,
        max_research_searches=2,
        research_instructions="Prefer official sources.",
        enabled=True,
        config={"agent": "Careful research."},
    )


def _snapshot_provider():
    return SimpleNamespace(
        provider_type="openai",
        name="OpenAI",
        api_base="https://api.openai.com/v1",
        enabled=True,
        api_key_encrypted="encrypted-secret-one",
    )


def test_execution_snapshot_round_trips_and_pins_request_agent_and_provider_route():
    request = {"agent_ids": ["agent-1"], "connections": []}
    agent = _snapshot_agent()
    provider = _snapshot_provider()
    snapshot = AgentExecutionSnapshot.build(
        request, [agent], "Shared workspace rules.", [provider]
    )

    restored = AgentExecutionSnapshot.from_state(snapshot.to_state())
    restored.verify_matches(
        request, [agent], "Shared workspace rules.", [provider]
    )

    assert restored.sha256 == snapshot.sha256
    assert restored.to_state()["agents"][0]["agent_id"] == "agent-1"
    assert "system_prompt" not in str(restored.to_state())


@pytest.mark.parametrize(
    "change",
    [
        lambda request, agent, provider: request.update({"connections": [{"source_id": "a", "target_id": "b"}]}),
        lambda request, agent, provider: setattr(agent, "system_prompt", "A changed system prompt."),
        lambda request, agent, provider: setattr(agent, "max_tokens", 901),
        lambda request, agent, provider: setattr(agent, "config", {"agent": "Changed context."}),
        lambda request, agent, provider: setattr(provider, "api_base", "https://other.example/v1"),
    ],
)
def test_execution_snapshot_rejects_request_agent_or_provider_drift(change):
    request = {"agent_ids": ["agent-1"], "connections": []}
    agent = _snapshot_agent()
    provider = _snapshot_provider()
    snapshot = AgentExecutionSnapshot.build(
        request, [agent], "Shared workspace rules.", [provider]
    )
    change(request, agent, provider)

    with pytest.raises(ExecutionSnapshotError, match="changed after this run"):
        snapshot.verify_matches(
            request, [agent], "Shared workspace rules.", [provider]
        )


def test_execution_snapshot_allows_provider_credential_rotation():
    request = {"agent_ids": ["agent-1"], "connections": []}
    agent = _snapshot_agent()
    provider = _snapshot_provider()
    snapshot = AgentExecutionSnapshot.build(
        request, [agent], "Shared workspace rules.", [provider]
    )
    provider.api_key_encrypted = "encrypted-secret-two"

    snapshot.verify_matches(
        request, [agent], "Shared workspace rules.", [provider]
    )


def test_execution_snapshot_rejects_tampered_or_incomplete_manifests():
    snapshot = AgentExecutionSnapshot.build(
        {"agent_ids": ["agent-1"], "connections": []},
        [_snapshot_agent()],
        "Shared workspace rules.",
        [_snapshot_provider()],
    )
    tampered = snapshot.to_state()
    tampered["agents"][0]["sha256"] = "0" * 64

    with pytest.raises(ExecutionSnapshotError, match="integrity validation"):
        AgentExecutionSnapshot.from_state(tampered)

    incomplete = snapshot.to_state()
    incomplete.pop("providers")
    with pytest.raises(ExecutionSnapshotError, match="missing or malformed"):
        AgentExecutionSnapshot.from_state(incomplete)

def test_execution_snapshot_is_stable_when_provider_rows_are_returned_in_a_different_order():
    request = {"agent_ids": ["agent-1"], "connections": []}
    agent = _snapshot_agent()
    openai = _snapshot_provider()
    local = SimpleNamespace(
        provider_type="ollama",
        name="Local Ollama",
        api_base="http://127.0.0.1:11434",
        enabled=True,
        api_key_encrypted=None,
    )

    first = AgentExecutionSnapshot.build(
        request, [agent], "Shared workspace rules.", [openai, local]
    )
    second = AgentExecutionSnapshot.build(
        request, [agent], "Shared workspace rules.", [local, openai]
    )

    assert first.sha256 == second.sha256



@pytest.mark.parametrize(
    "invalid_state",
    [None, {}, {"version": True}, {"version": 2}],
)
def test_run_budget_rejects_missing_or_unsupported_checkpoint_versions(invalid_state):
    with pytest.raises(BudgetStateInvalid, match="missing or has an unsupported version"):
        RunBudget.from_state(invalid_state, _agents())


@pytest.mark.parametrize(
    ("limit_key", "remaining_key"),
    [
        ("max_model_calls", "model_calls_remaining"),
        ("max_output_tokens", "reserved_output_tokens_remaining"),
        ("max_research_searches", "research_searches_remaining"),
        ("max_tool_calls", "tool_calls_remaining"),
    ],
)
@pytest.mark.parametrize("invalid_limit", [None, "larger-than-policy", True, -1])
def test_run_budget_disables_a_resource_when_its_saved_ceiling_is_invalid(
    limit_key, remaining_key, invalid_limit
):
    agents = _agents()
    state = RunBudget.for_agents(agents).to_state()
    state[limit_key] = invalid_limit

    restored = RunBudget.from_state(state, agents)

    assert restored.summary()[remaining_key] == 0

def test_evidence_audit_checks_source_identity_and_reports_unknown_citations():
    sources = [{
        "source_id": "researcher-agent-1-r1-S1",
        "title": "Primary research",
        "url": "https://example.org/report",
        "published_date": "2026-12-01",
        "origin_agent_id": "agent-1",
        "origin_agent_name": "Researcher",
        "content_sha256": "a" * 64,
    }]
    report = assess_output_evidence(
        "The report supports this finding [researcher-agent-1-r1-S1]. "
        "A second statement cites missing evidence [invented-source-S9].",
        sources,
    )

    assert report["status"] == "review_required"
    assert report["review_required"] is True
    assert report["cited_source_ids"] == ["researcher-agent-1-r1-S1"]
    assert report["unknown_source_ids"] == ["invented-source-S9"]
    assert report["uncited_source_ids"] == []
    assert report["citation_sentence_count"] == 1
    assert report["sentence_count"] == 2
    assert report["citation_sentence_coverage"] == 0.5
    assert report["sources"][0]["origin_agent_id"] == "agent-1"
    assert report["source_support_verified"] is False
    assert "not a semantic fact-check" in report["limitations"]


def test_evidence_audit_detects_conflicting_source_id_provenance():
    sources = [
        {
            "source_id": "shared-source-S1",
            "title": "First source",
            "url": "https://example.org/one",
        },
        {
            "source_id": "shared-source-S1",
            "title": "Conflicting source",
            "url": "https://example.org/two",
        },
    ]

    report = assess_output_evidence(
        "The evidence supports the result [shared-source-S1].",
        sources,
    )

    assert report["status"] == "review_required"
    assert report["conflicting_source_ids"] == ["shared-source-S1"]
    assert report["unknown_source_ids"] == ["shared-source-S1"]
    assert report["sources"] == []


def test_evidence_audit_distinguishes_absent_sources_from_unknown_citations():
    no_sources = assess_output_evidence("A general answer with no citations.", [])
    failed = assess_output_evidence("", [], execution_failed=True)

    assert no_sources["status"] == "not_assessed"
    assert no_sources["review_required"] is False
    assert no_sources["source_count"] == 0
    assert failed["status"] == "review_required"
    assert failed["review_required"] is True
    assert failed["output_nonempty"] is False



def test_run_policy_allows_a_complete_run_with_valid_step_audits():
    report = assess_run_policy(
        steps=[
            {
                "agent_id": "research",
                "status": "completed",
                "evidence": {
                    "review_required": False,
                    "status": "not_assessed",
                    "output_nonempty": True,
                },
            },
            {
                "agent_id": "synthesis",
                "status": "completed",
                "evidence": {
                    "review_required": False,
                    "status": "checked",
                    "output_nonempty": True,
                },
            },
        ],
        actions=[{"action_id": "a1", "tool_name": "write_file", "status": "executed"}],
        expected_agent_ids=["research", "synthesis"],
        expected_terminal_agent_ids=["synthesis"],
        completed_terminal_agent_ids=["synthesis"],
        final_output_present=True,
    )

    assert report["verdict"] == "allow"
    assert report["completion_allowed"] is True
    assert report["human_review_required"] is False
    assert report["finding_count"] == 0
    assert report["checked_step_count"] == 2
    assert report["checked_action_count"] == 1


def test_run_policy_requires_review_for_partial_steps_and_unresolved_actions():
    report = assess_run_policy(
        steps=[
            {
                "agent_id": "reviewer",
                "status": "partial",
                "evidence": {"review_required": True, "status": "review_required"},
            }
        ],
        actions=[
            {"action_id": "unknown-action", "tool_name": "send_email", "status": "outcome_unknown"},
            {"action_id": "pending-action", "tool_name": "publish", "status": "pending_approval"},
        ],
        expected_agent_ids=["reviewer"],
        expected_terminal_agent_ids=["reviewer"],
        completed_terminal_agent_ids=["reviewer"],
        final_output_present=True,
    )

    assert report["verdict"] == "review"
    assert report["completion_allowed"] is False
    assert report["human_review_required"] is True
    codes = {item["code"] for item in report["findings"]}
    assert "agent_step_partial" in codes
    assert "evidence_review_required" in codes
    assert "action_outcome_unknown" in codes
    assert "action_approval_pending" in codes


def test_run_policy_requires_semantic_review_when_known_sources_are_cited():
    base_step = {
        "agent_id": "researcher",
        "status": "completed",
        "evidence": {
            "review_required": False,
            "cited_source_ids": ["research-source-S1"],
        },
    }
    missing_review = assess_run_policy(
        steps=[base_step],
        actions=[],
        expected_agent_ids=["researcher"],
        expected_terminal_agent_ids=["researcher"],
        completed_terminal_agent_ids=["researcher"],
        final_output_present=True,
    )
    assert missing_review["verdict"] == "review"
    assert any(
        finding["code"] == "semantic_claim_review_missing_or_invalid"
        for finding in missing_review["findings"]
    )

    review_required = assess_run_policy(
        steps=[{
            **base_step,
            "evidence": {
                **base_step["evidence"],
                "semantic_review": {"review_required": True, "status": "review_required"},
            },
        }],
        actions=[],
        expected_agent_ids=["researcher"],
        expected_terminal_agent_ids=["researcher"],
        completed_terminal_agent_ids=["researcher"],
        final_output_present=True,
    )
    assert review_required["verdict"] == "review"
    assert any(
        finding["code"] == "semantic_claim_review_required"
        for finding in review_required["findings"]
    )


def test_run_policy_fails_closed_for_missing_audit_and_terminal_output():
    report = assess_run_policy(
        steps=[
            {"agent_id": "legacy", "status": "completed", "evidence": {}},
        ],
        actions=[],
        expected_agent_ids=["legacy", "missing-node"],
        expected_terminal_agent_ids=["legacy", "missing-branch"],
        completed_terminal_agent_ids=["legacy"],
        final_output_present=False,
    )

    assert report["verdict"] == "deny"
    assert report["completion_allowed"] is False
    codes = {item["code"] for item in report["findings"]}
    assert "evidence_audit_missing_or_invalid" in codes
    assert "agent_execution_missing" in codes
    assert "terminal_output_missing" in codes
    assert "final_output_missing" in codes


def test_run_policy_accepts_confirmed_safe_action_refusals_as_terminal():
    report = assess_run_policy(
        steps=[
            {
                "agent_id": "agent-1",
                "status": "completed",
                "evidence": {"review_required": False, "status": "not_assessed"},
            }
        ],
        actions=[
            {"action_id": "blocked-write", "tool_name": "send_email", "status": "blocked"},
            {"action_id": "denied-write", "tool_name": "publish", "status": "denied"},
            {"action_id": "never-dispatched", "tool_name": "create_branch", "status": "not_dispatched"},
        ],
        expected_agent_ids=["agent-1"],
        expected_terminal_agent_ids=["agent-1"],
        completed_terminal_agent_ids=["agent-1"],
        final_output_present=True,
    )

    assert report["verdict"] == "allow"
    assert report["completion_allowed"] is True
    assert report["checked_action_count"] == 3
    assert report["findings"] == []


def test_semantic_review_input_selects_only_known_cited_sentences_and_source_excerpts():
    sources = [{
        "source_id": "research-source-S1",
        "title": "Recycling report",
        "url": "https://example.org/recycling",
        "content_excerpt": "The plant processed 12,000 tonnes of battery waste in 2025.",
    }]
    packet = build_semantic_review_input(
        "The plant processed 12,000 tonnes in 2025 [research-source-S1]. "
        "A separate sentence is not cited.",
        sources,
    )

    assert packet["status"] == "ready"
    assert packet["claims"][0]["claim_id"] == "C1"
    assert packet["claims"][0]["source_ids"] == ["research-source-S1"]
    assert packet["sources"][0]["excerpt"].startswith("The plant processed")
    assert packet["uncited_sentence_count"] == 1


def test_semantic_review_requires_exact_source_ids_and_grounded_quotes():
    packet = build_semantic_review_input(
        "The plant processed 12,000 tonnes in 2025 [research-source-S1].",
        [{
            "source_id": "research-source-S1",
            "title": "Report",
            "url": "https://example.org/report",
            "content_excerpt": "The plant processed 12,000 tonnes of battery waste in 2025.",
        }],
    )
    report = assess_semantic_claim_review(
        json.dumps({"claims": [{
            "claim_id": "C1",
            "assessment": "supported",
            "confidence": "high",
            "source_ids": ["research-source-S1"],
            "supporting_quote": "The plant processed 12,000 tonnes of battery waste",
            "rationale": "The excerpt directly matches the statement.",
        }]}),
        packet,
        reviewer_model="provider/reviewer",
        reviewer_independence="different_configured_model",
    )

    assert report["status"] == "assessed"
    assert report["review_required"] is False
    assert report["claims"][0]["quote_verified_against_excerpt"] is True
    assert report["semantic_support_verified"] is False


def test_semantic_review_downgrades_unmatched_quote_and_unknown_source_ids():
    packet = build_semantic_review_input(
        "Output rose by 40 percent [research-source-S1].",
        [{
            "source_id": "research-source-S1",
            "title": "Report",
            "url": "https://example.org/report",
            "content_excerpt": "Output rose by 10 percent during the year.",
        }],
    )
    report = assess_semantic_claim_review(
        json.dumps({"claims": [{
            "claim_id": "C1",
            "assessment": "supported",
            "confidence": "high",
            "source_ids": ["invented-source-S9"],
            "supporting_quote": "Output rose by 40 percent",
            "rationale": "Claim appears supported.",
        }]}),
        packet,
        reviewer_model="provider/reviewer",
        reviewer_independence="same_model_second_pass",
    )

    assert report["status"] == "review_required"
    assert report["review_required"] is True
    assert report["claims"][0]["assessment"] == "unverified"
    assert report["claims"][0]["quote_verified_against_excerpt"] is False


def test_semantic_review_budget_has_an_independent_fail_closed_checkpoint():
    agents = _agents()
    budget = SemanticReviewBudget.for_agents(agents)
    budget.reserve_review_call()
    state = budget.to_state()
    restored = SemanticReviewBudget.from_state(state, agents)

    assert restored.to_state() == state
    assert restored.summary()["review_calls_remaining"] == budget.max_calls - 1

    del state["calls_used"]
    malformed = SemanticReviewBudget.from_state(state, agents)
    assert malformed.summary()["review_calls_remaining"] == 0
    assert SemanticReviewBudget.from_state(None, agents).max_calls == 0

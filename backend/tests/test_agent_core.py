from types import SimpleNamespace

import pytest

from app.agent_core import (
    AgentExecutionGraph,
    BudgetExceeded,
    RunBudget,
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

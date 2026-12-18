import pytest
from pydantic import ValidationError

from app.schemas import (
    MAX_WORKFLOW_AGENTS,
    MAX_WORKFLOW_CONNECTIONS,
    AgentCreate,
    AgentUpdate,
    EcosystemBudgetUpdate,
    IntegrationCreate,
    ProviderCreate,
    ProviderUpdate,
    RunCreate,
    WorkflowConnection,
    WorkflowHandoffEnvelope,
    WorkflowExecutionSnapshot,
    WorkflowDiagramOut,
    WorkflowDiagramUpdate,
    WorkspaceProductGitAutomationUpdate,
)


def test_ecosystem_budget_requires_a_real_iso_4217_currency_code():
    assert EcosystemBudgetUpdate(total_limit="100", currency="usd").currency == "USD"
    assert EcosystemBudgetUpdate(total_limit="100", currency="eur").currency == "EUR"

    for invalid in ("ÅBC", "US1", "US", "USDD", "ZZZ"):
        with pytest.raises(ValidationError):
            EcosystemBudgetUpdate(total_limit="100", currency=invalid)


def test_agent_requires_provider_prefixed_model():
    with pytest.raises(ValidationError):
        AgentCreate(name="Analyst", role="Research", model="gpt-4o", system_prompt="You are a careful analyst.")


def test_agent_model_identifier_is_trimmed():
    agent = AgentCreate(
        name="  Market    Analyst  ",
        role=" Research ",
        model=" groq/llama-3.3-70b-versatile ",
        system_prompt=" You are a careful analyst. ",
    )
    assert agent.name == "Market Analyst"
    assert agent.model == "groq/llama-3.3-70b-versatile"


def test_agent_update_normalizes_agent_names():
    update = AgentUpdate(name="  MARKET    Analyst  ")
    assert update.name == "MARKET Analyst"

def test_model_identifier_allows_slashes_inside_the_upstream_model_id():
    agent = AgentCreate(
        name="Analyst",
        role="Research",
        model="groq/openai/gpt-oss-120b",
        system_prompt="You are a careful analyst.",
    )
    provider_prefix, model_id = agent.model.split("/", 1)
    assert provider_prefix == "groq"
    assert model_id == "openai/gpt-oss-120b"



def test_agent_research_profile_has_independent_defaults_and_limits():
    agent = AgentCreate(
        name="Market analyst",
        role="Market research",
        model="openai/gpt-4.1-mini",
        system_prompt="You are a careful market analyst.",
    )
    assert agent.web_research_enabled is True
    assert agent.max_research_searches == 2
    assert agent.research_instructions == ""

    customized = AgentCreate(
        name="Risk analyst",
        role="Risk",
        model="openai/gpt-4.1-mini",
        system_prompt="You investigate operational and regulatory risks.",
        web_research_enabled=False,
        max_research_searches=4,
        research_instructions="Prioritize regulators and primary legal materials.",
    )
    assert customized.web_research_enabled is False
    assert customized.max_research_searches == 4
    assert customized.research_instructions.startswith("Prioritize")
    assert customized.query == "Perform the task described in the workflow context."


def test_agent_output_token_budget_has_a_default_and_can_be_customized():
    default_agent = AgentCreate(
        name="Analyst",
        role="Research",
        model="openai/gpt-4.1-mini",
        system_prompt="You are a careful analyst.",
    )
    customized_agent = AgentCreate(
        name="Long-form analyst",
        role="Research",
        model="openai/gpt-4.1-mini",
        system_prompt="You are a careful analyst.",
        max_tokens=3072,
    )
    assert default_agent.max_tokens == 1200
    assert customized_agent.max_tokens == 3072
    assert AgentUpdate(max_tokens=2048).max_tokens == 2048

    with pytest.raises(ValidationError):
        AgentCreate(
            name="Analyst",
            role="Research",
            model="openai/gpt-4.1-mini",
            system_prompt="You are a careful analyst.",
            max_tokens=127,
        )
    with pytest.raises(ValidationError):
        AgentUpdate(max_tokens=4097)


def test_agent_research_search_budget_is_bounded():
    with pytest.raises(ValidationError):
        AgentCreate(
            name="Analyst",
            role="Research",
            model="openai/gpt-4.1-mini",
            system_prompt="You are a careful analyst.",
            max_research_searches=5,
        )
    with pytest.raises(ValidationError):
        AgentUpdate(max_research_searches=0)


def test_all_agent_boxes_share_query_and_research_fields():
    source_box = AgentCreate(
        name="Market researcher",
        role="Market analysis",
        query="Investigate the energy market.",
        model="openai/gpt-4.1-mini",
        system_prompt="You are a careful market researcher.",
        research_instructions="Prefer official statistics.",
        max_research_searches=3,
    )
    target_box = AgentCreate(
        name="Market reviewer",
        role="Critical review",
        query="Challenge the findings and identify missing evidence.",
        model="openai/gpt-4.1-mini",
        system_prompt="You are a careful reviewer.",
        research_instructions="Check independent primary sources.",
    )

    assert source_box.query == "Investigate the energy market."
    assert source_box.research_instructions == "Prefer official statistics."
    assert target_box.query.startswith("Challenge the findings")
    assert target_box.research_instructions == "Check independent primary sources."


def test_query_and_research_instructions_can_be_updated_on_any_agent_box():
    update = AgentUpdate(
        query="Assess the market from a regulatory perspective.",
        research_instructions="Prioritize official regulator publications.",
    )

    assert update.query == "Assess the market from a regulatory perspective."
    assert update.research_instructions == "Prioritize official regulator publications."
    assert AgentUpdate(query="A replacement task.").query == "A replacement task."


def test_update_rejects_null_for_required_database_fields():
    with pytest.raises(ValidationError):
        AgentUpdate(name=None)
    with pytest.raises(ValidationError):
        ProviderUpdate(enabled=None)


def test_provider_base_must_be_http_url_without_embedded_credentials():
    with pytest.raises(ValidationError):
        ProviderCreate(name="Custom API", provider_type="custom_api", api_base="file:///tmp/model")
    with pytest.raises(ValidationError):
        ProviderCreate(
            name="Custom API",
            provider_type="custom_api",
            api_base="https://user:password@example.com/v1",
        )
    with pytest.raises(ValidationError):
        ProviderCreate(
            name="Custom API",
            provider_type="custom_api",
            api_base="https://example.com/v1?api_key=secret",
        )


def test_provider_creation_generates_prefix_and_accepts_api_key():
    provider = ProviderCreate(name="Together AI", api_key="provider-secret")
    assert provider.provider_type == "together_ai"
    assert provider.api_key == "provider-secret"


def test_provider_creation_rejects_blank_api_key():
    with pytest.raises(ValidationError):
        ProviderCreate(name="Groq", api_key="   ")


def test_provider_api_key_can_be_cleared_but_not_updated_ambiguously():
    assert ProviderUpdate(clear_api_key=True).clear_api_key is True
    with pytest.raises(ValidationError):
        ProviderUpdate(api_key="new-secret", clear_api_key=True)
    with pytest.raises(ValidationError):
        ProviderUpdate(api_key="   ")


def test_run_agent_count_has_a_hard_workflow_wide_limit():
    accepted = RunCreate(
        agent_ids=[f"agent-{index}" for index in range(MAX_WORKFLOW_AGENTS)]
    )
    assert len(accepted.agent_ids) == MAX_WORKFLOW_AGENTS

    with pytest.raises(ValidationError):
        RunCreate(
            agent_ids=[f"agent-{index}" for index in range(MAX_WORKFLOW_AGENTS + 1)]
        )


def test_workflow_graph_payloads_are_bounded_to_the_runtime_capacity():
    agent_ids = [f"agent-{index}" for index in range(MAX_WORKFLOW_AGENTS)]
    connections = [
        WorkflowConnection(source_id=agent_ids[source], target_id=agent_ids[target])
        for source in range(MAX_WORKFLOW_AGENTS)
        for target in range(source + 1, MAX_WORKFLOW_AGENTS)
    ]
    assert len(connections) == MAX_WORKFLOW_CONNECTIONS

    diagram = WorkflowDiagramUpdate(
        node_ids=agent_ids,
        positions={
            agent_id: {"x": index * 10, "y": 0}
            for index, agent_id in enumerate(agent_ids)
        },
        scales={agent_id: 1.0 for agent_id in agent_ids},
        connections=connections,
    )
    run = RunCreate(agent_ids=agent_ids, connections=connections)
    assert len(diagram.node_ids) == MAX_WORKFLOW_AGENTS
    assert len(diagram.connections) == MAX_WORKFLOW_CONNECTIONS
    assert len(run.connections) == MAX_WORKFLOW_CONNECTIONS

    with pytest.raises(ValidationError):
        WorkflowDiagramUpdate(node_ids=agent_ids + ["agent-overflow"])
    with pytest.raises(ValidationError):
        RunCreate(
            agent_ids=agent_ids,
            connections=connections + [connections[0]],
        )
    with pytest.raises(ValidationError):
        WorkflowConnection(source_id="x" * 37, target_id="agent-1")


def test_run_requires_an_ordered_workflow_and_defaults_output_tokens():
    run = RunCreate(agent_ids=["question-1", "specialist-1"])
    assert run.agent_ids == ["question-1", "specialist-1"]
    assert run.max_tokens == 1200


def test_blank_prompts_and_duplicate_agents_are_rejected():
    with pytest.raises(ValidationError):
        RunCreate(agent_ids=[])
    with pytest.raises(ValidationError):
        RunCreate(agent_ids=["agent-1", "agent-1"])
    with pytest.raises(ValidationError):
        RunCreate(agent_ids=["agent-1", "   "])




def test_run_rejects_cyclic_connections_before_execution():
    with pytest.raises(ValidationError, match="cycle"):
        RunCreate(
            agent_ids=["agent-a", "agent-b", "agent-c"],
            connections=[
                WorkflowConnection(source_id="agent-a", target_id="agent-b"),
                WorkflowConnection(source_id="agent-b", target_id="agent-c"),
                WorkflowConnection(source_id="agent-c", target_id="agent-a"),
            ],
        )


def test_saved_workflow_diagram_rejects_cyclic_connections():
    with pytest.raises(ValidationError, match="cycle"):
        WorkflowDiagramUpdate(
            node_ids=["agent-a", "agent-b", "agent-c"],
            connections=[
                WorkflowConnection(source_id="agent-a", target_id="agent-b"),
                WorkflowConnection(source_id="agent-b", target_id="agent-c"),
                WorkflowConnection(source_id="agent-c", target_id="agent-a"),
            ],
        )


def test_run_accepts_explicit_fan_out_connections():
    run = RunCreate(
        agent_ids=["question-1", "specialist-1", "specialist-2"],
        connections=[
            WorkflowConnection(source_id="question-1", target_id="specialist-1"),
            WorkflowConnection(source_id="question-1", target_id="specialist-2"),
        ],
    )
    assert len(run.connections) == 2
    assert run.connections[0].source_id == "question-1"


def test_run_rejects_invalid_or_duplicate_connections():
    with pytest.raises(ValidationError):
        RunCreate(
            agent_ids=["question-1", "specialist-1"],
            connections=[WorkflowConnection(source_id="question-1", target_id="missing")],
        )
    with pytest.raises(ValidationError):
        RunCreate(
            agent_ids=["question-1", "specialist-1"],
            connections=[
                WorkflowConnection(source_id="question-1", target_id="specialist-1"),
                WorkflowConnection(source_id="question-1", target_id="specialist-1"),
            ],
        )
    with pytest.raises(ValidationError):
        WorkflowConnection(source_id="  ", target_id="specialist-1")



def test_workflow_and_run_schemas_accept_more_than_twelve_agents_and_sixty_six_edges():
    agent_ids = [f"agent-{index}" for index in range(14)]
    connections = [
        WorkflowConnection(source_id=agent_ids[source], target_id=agent_ids[target])
        for source in range(len(agent_ids))
        for target in range(source + 1, len(agent_ids))
    ]
    assert len(connections) == 91

    diagram = WorkflowDiagramUpdate(
        node_ids=agent_ids,
        positions={agent_id: {"x": index * 100, "y": 0}
                   for index, agent_id in enumerate(agent_ids)},
        connections=connections,
    )
    run = RunCreate(agent_ids=agent_ids, connections=connections)

    assert len(diagram.node_ids) == 14
    assert len(diagram.connections) == 91
    assert len(run.agent_ids) == 14
    assert len(run.connections) == 91


def test_saved_workflow_diagram_accepts_nodes_positions_sizes_and_arrows():
    diagram = WorkflowDiagramUpdate(
        node_ids=["question-1", "specialist-1", "specialist-2"],
        positions={
            "question-1": {"x": 120, "y": 80},
            "specialist-1": {"x": 560, "y": 160},
        },
        scales={"question-1": 1.0, "specialist-1": 1.25},
        connections=[
            WorkflowConnection(source_id="question-1", target_id="specialist-1"),
            WorkflowConnection(source_id="question-1", target_id="specialist-2"),
        ],
    )
    assert diagram.node_ids == ["question-1", "specialist-1", "specialist-2"]
    assert diagram.positions["specialist-1"].x == 560
    assert diagram.scales["specialist-1"] == 1.25
    assert len(diagram.connections) == 2


def test_saved_workflow_diagram_rejects_invalid_positions_sizes_and_arrows():
    with pytest.raises(ValidationError):
        WorkflowDiagramUpdate(
            node_ids=["question-1"],
            positions={"missing-agent": {"x": 10, "y": 10}},
        )
    with pytest.raises(ValidationError):
        WorkflowDiagramUpdate(
            node_ids=["question-1"],
            scales={"question-1": 1.6},
        )
    with pytest.raises(ValidationError):
        WorkflowDiagramUpdate(
            node_ids=["question-1", "specialist-1"],
            connections=[
                WorkflowConnection(source_id="question-1", target_id="missing-agent")
            ],
        )
    with pytest.raises(ValidationError):
        WorkflowDiagramUpdate(node_ids=["question-1", "question-1"])


def test_saved_workflow_diagram_response_can_represent_a_never_saved_diagram():
    empty = WorkflowDiagramOut(
        node_ids=[],
        positions={},
        scales={},
        connections=[],
        updated_at=None,
    )
    assert empty.node_ids == []
    assert empty.updated_at is None



def test_integration_accepts_either_inline_openapi_or_hosted_spec_url():
    inline = IntegrationCreate(
        name="Email API",
        base_url="https://api.example.com/v1",
        openapi_spec={
            "openapi": "3.0.3",
            "info": {"title": "Email", "version": "1"},
            "paths": {"/messages": {"post": {"operationId": "sendMessage"}}},
        },
    )
    hosted = IntegrationCreate(
        name="Image API",
        base_url="https://images.example.com/v1",
        openapi_url="https://images.example.com/openapi.json",
    )

    assert inline.openapi_spec is not None
    assert hosted.openapi_url == "https://images.example.com/openapi.json"


def test_integration_requires_exactly_one_openapi_source():
    with pytest.raises(ValidationError):
        IntegrationCreate(
            name="Missing spec",
            base_url="https://api.example.com/v1",
        )
    with pytest.raises(ValidationError):
        IntegrationCreate(
            name="Two specs",
            base_url="https://api.example.com/v1",
            openapi_spec={"openapi": "3.0.3", "paths": {"/": {"get": {}}}},
            openapi_url="https://api.example.com/openapi.json",
        )


def test_integration_openapi_url_rejects_query_and_non_https_external_urls():
    with pytest.raises(ValidationError):
        IntegrationCreate(
            name="Query URL",
            base_url="https://api.example.com/v1",
            openapi_url="https://api.example.com/openapi.json?token=secret",
        )
    with pytest.raises(ValidationError):
        IntegrationCreate(
            name="Insecure URL",
            base_url="https://api.example.com/v1",
            openapi_url="http://api.example.com/openapi.json",
        )


def test_workspace_product_git_automation_requires_push_for_draft_prs():
    with pytest.raises(ValidationError):
        WorkspaceProductGitAutomationUpdate(
            git_auto_push_enabled=False,
            git_auto_draft_pr_enabled=True,
        )

    disabled = WorkspaceProductGitAutomationUpdate()
    assert disabled.git_auto_push_enabled is False
    assert disabled.git_auto_draft_pr_enabled is False

    enabled = WorkspaceProductGitAutomationUpdate(
        git_auto_push_enabled=True,
        git_auto_draft_pr_enabled=True,
    )
    assert enabled.git_auto_push_enabled is True
    assert enabled.git_auto_draft_pr_enabled is True



def test_workflow_auto_spawn_mode_defaults_on_and_can_be_disabled():
    diagram = WorkflowDiagramUpdate()
    disabled_diagram = WorkflowDiagramUpdate(auto_spawn_enabled=False)
    legacy_run = RunCreate(agent_ids=["agent-1"])
    disabled_run = RunCreate(agent_ids=["agent-1"], allow_auto_spawn=False)

    assert diagram.auto_spawn_enabled is True
    assert disabled_diagram.auto_spawn_enabled is False
    assert legacy_run.allow_auto_spawn is True
    assert disabled_run.allow_auto_spawn is False



def test_workflow_connections_enforce_explicit_output_to_input_ports():
    edge = WorkflowConnection(source_id="agent-a", target_id="agent-b")
    assert edge.source_port == "output"
    assert edge.target_port == "input"
    assert edge.model_dump() == {
        "source_id": "agent-a",
        "source_port": "output",
        "target_id": "agent-b",
        "target_port": "input",
    }

    with pytest.raises(ValidationError):
        WorkflowConnection(
            source_id="agent-a",
            source_port="input",
            target_id="agent-b",
            target_port="input",
        )
    with pytest.raises(ValidationError):
        WorkflowConnection(
            source_id="agent-a",
            source_port="output",
            target_id="agent-b",
            target_port="output",
        )


def test_saved_workflow_mode_is_persistable_and_defaults_to_unsupervised():
    default_diagram = WorkflowDiagramUpdate()
    supervised_diagram = WorkflowDiagramUpdate(operating_mode="supervised")

    assert default_diagram.operating_mode == "unsupervised"
    assert supervised_diagram.operating_mode == "supervised"
    assert RunCreate(agent_ids=["agent-a"]).operating_mode == "unsupervised"

    response = WorkflowDiagramOut(
        node_ids=["agent-a", "agent-b"],
        positions={},
        scales={},
        connections=[WorkflowConnection(source_id="agent-a", target_id="agent-b")],
        operating_mode="supervised",
    )
    assert response.operating_mode == "supervised"
    assert response.connections[0].source_port == "output"
    assert response.connections[0].target_port == "input"

    with pytest.raises(ValidationError):
        WorkflowDiagramUpdate(operating_mode="automatic")



def test_workflow_handoff_envelope_is_versioned_bounded_and_privacy_labelled():
    envelope = WorkflowHandoffEnvelope(
        handoff_id="run-1:agent-a:v1",
        run_id="run-1",
        source_agent_id="agent-a",
        source_agent_name="Researcher",
        recipient_agent_ids=["agent-b"],
        query="Research the market.",
        context=[{
            "kind": "upstream",
            "source_agent_id": "agent-c",
            "source_agent_name": "Analyst",
            "content": "Earlier evidence summary.",
        }],
        response="Market research result.",
        memory="Sanitized workflow memory.",
        rendered="Rendered prompt context.",
        created_at="2026-12-18T00:00:00Z",
    )
    assert envelope.version == 1
    assert envelope.recipient_agent_ids == ["agent-b"]
    assert envelope.privacy.classification == "workflow_shared"
    assert "credentials" in envelope.privacy.excluded_private_data

    with pytest.raises(ValidationError):
        WorkflowHandoffEnvelope(
            handoff_id="run-1:agent-a:v1",
            run_id="run-1",
            source_agent_id="agent-a",
            source_agent_name="Researcher",
            recipient_agent_ids=["agent-b"],
            query="Research the market.",
            context=[{"kind": "upstream", "content": "Missing source."}],
            response="Market research result.",
            rendered="Rendered prompt context.",
            created_at="2026-12-18T00:00:00Z",
        )
    with pytest.raises(ValidationError):
        WorkflowHandoffEnvelope(
            handoff_id="run-1:agent-a:v1",
            run_id="run-1",
            source_agent_id="agent-a",
            source_agent_name="Researcher",
            recipient_agent_ids=["agent-b"],
            query="Research the market.",
            response="Market research result.",
            privacy={"excluded_private_data": []},
            rendered="Rendered prompt context.",
            created_at="2026-12-18T00:00:00Z",
        )

    with pytest.raises(ValidationError):
        WorkflowHandoffEnvelope(
            handoff_id="run-1:agent-a:v1",
            run_id="run-1",
            source_agent_id="agent-a",
            source_agent_name="Researcher",
            recipient_agent_ids=["agent-b", "agent-b"],
            query="Research the market.",
            response="Market research result.",
            rendered="Rendered prompt context.",
            created_at="2026-12-18T00:00:00Z",
        )
    with pytest.raises(ValidationError):
        WorkflowHandoffEnvelope(
            handoff_id="run-1:agent-a:v1",
            run_id="run-1",
            source_agent_id="agent-a",
            source_agent_name="Researcher",
            recipient_agent_ids=["agent-a"],
            query="Research the market.",
            response="Market research result.",
            rendered="Rendered prompt context.",
            created_at="2026-12-18T00:00:00Z",
        )



def test_shared_workflow_context_is_not_misrepresented_as_an_upstream_agent():
    from app.schemas import WorkflowHandoffContext

    context = WorkflowHandoffContext(
        kind="workflow_context",
        content="Workspace-wide execution policy and capability summary.",
    )
    assert context.source_agent_id is None
    assert context.source_agent_name is None

    with pytest.raises(ValidationError):
        WorkflowHandoffContext(
            kind="upstream",
            source_agent_name="Unidentified source",
            content="Unattributed contribution.",
        )
    with pytest.raises(ValidationError):
        WorkflowHandoffContext(
            kind="workflow_context",
            source_agent_id="agent-a",
            source_agent_name="Agent A",
            content="This must be graph-attributed upstream context instead.",
        )



def test_workflow_execution_snapshot_is_immutable_and_allows_only_delegation_extensions():
    request = RunCreate(
        agent_ids=["root-a", "root-b"],
        connections=[WorkflowConnection(source_id="root-a", target_id="root-b")],
        operating_mode="supervised",
        allow_auto_spawn=True,
    )
    snapshot = WorkflowExecutionSnapshot.from_request("run-snapshot-1", request)
    serialized = snapshot.model_dump(mode="json")

    assert snapshot.digest == WorkflowExecutionSnapshot.model_validate(serialized).digest
    assert snapshot.agent_ids == ["root-a", "root-b"]
    assert snapshot.connections[0].source_port == "output"
    assert snapshot.connections[0].target_port == "input"

    delegated_request = RunCreate(
        agent_ids=["root-a", "root-b", "child-a"],
        connections=[
            WorkflowConnection(source_id="root-a", target_id="root-b"),
            WorkflowConnection(source_id="root-a", target_id="child-a"),
        ],
        operating_mode="supervised",
        allow_auto_spawn=True,
    )
    snapshot.assert_compatible_request(delegated_request, expected_run_id="run-snapshot-1")

    changed_edge = dict(serialized)
    changed_edge["connections"] = [{
        "source_id": "root-b",
        "source_port": "output",
        "target_id": "root-a",
        "target_port": "input",
    }]
    with pytest.raises(ValidationError):
        WorkflowExecutionSnapshot.model_validate(changed_edge)

    changed_mode = delegated_request.model_copy(update={"operating_mode": "unsupervised"})
    with pytest.raises(ValueError):
        snapshot.assert_compatible_request(changed_mode)

    removed_root = RunCreate(agent_ids=["root-a"], connections=[])
    with pytest.raises(ValueError):
        snapshot.assert_compatible_request(removed_root)

import pytest
from pydantic import ValidationError

from app.schemas import AgentCreate, AgentUpdate, ProviderCreate, ProviderUpdate, RunCreate, WorkflowConnection, WorkflowDiagramOut, WorkflowDiagramUpdate


def test_agent_requires_provider_prefixed_model():
    with pytest.raises(ValidationError):
        AgentCreate(name="Analyst", role="Research", model="gpt-4o", system_prompt="You are a careful analyst.")


def test_agent_model_identifier_is_trimmed():
    agent = AgentCreate(
        name=" Analyst ",
        role=" Research ",
        model=" groq/llama-3.3-70b-versatile ",
        system_prompt=" You are a careful analyst. ",
    )
    assert agent.name == "Analyst"
    assert agent.role == "Research"
    assert agent.model == "groq/llama-3.3-70b-versatile"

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
        node_type="question",
        user_question="Assess the risks facing the company.",
        web_research_enabled=False,
        max_research_searches=4,
        research_instructions="Prioritize regulators and primary legal materials.",
    )
    assert customized.web_research_enabled is False
    assert customized.max_research_searches == 4
    assert customized.research_instructions.startswith("Prioritize")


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


def test_question_and_specialist_node_fields_are_separate():
    question = AgentCreate(
        name="Question source",
        role="Task starter",
        model="openai/gpt-4.1-mini",
        system_prompt="You are a careful task starter.",
        node_type="question",
        user_question="Investigate the energy market.",
        research_instructions="Prefer official statistics.",
    )
    assert question.node_type == "question"
    assert question.user_question == "Investigate the energy market."

    specialist = AgentCreate(
        name="Market analyst",
        role="Market research",
        model="openai/gpt-4.1-mini",
        system_prompt="You are a careful market analyst.",
    )
    assert specialist.node_type == "specialist"
    assert specialist.user_question is None
    assert specialist.research_instructions == ""


def test_question_node_requires_a_user_question_and_specialist_cannot_have_one():
    with pytest.raises(ValidationError):
        AgentCreate(
            name="Question source",
            role="Task starter",
            model="openai/gpt-4.1-mini",
            system_prompt="You are a careful task starter.",
            node_type="question",
        )
    with pytest.raises(ValidationError):
        AgentCreate(
            name="Specialist",
            role="Research",
            model="openai/gpt-4.1-mini",
            system_prompt="You are a careful researcher.",
            node_type="specialist",
            user_question="This is not allowed here.",
        )


def test_partial_updates_cannot_add_question_only_fields_to_specialists():
    with pytest.raises(ValidationError):
        AgentUpdate(user_question="A question without a question node type.")
    with pytest.raises(ValidationError):
        AgentUpdate(research_instructions="Prefer primary sources.")

    question_update = AgentUpdate(
        node_type="question",
        user_question="Assess the market.",
        research_instructions="Prefer official statistics.",
    )
    assert question_update.node_type == "question"
    assert question_update.user_question == "Assess the market."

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

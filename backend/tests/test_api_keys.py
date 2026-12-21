import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import HTTPException

from app import main
from app.models import WorkflowDiagram, WorkspaceAgentConfiguration, WorkspaceProduct
from app.schemas import (
    WorkflowConnection, WorkflowDiagramUpdate, WorkspaceAgentConfigurationUpdate,
    WorkspaceProductGitAutomationUpdate,
)


class _NestedTransaction:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        return False


def test_reveal_provider_api_key_decrypts_saved_credential(monkeypatch):
    provider = SimpleNamespace(provider_type="openai", api_key_encrypted="encrypted-token")
    session = SimpleNamespace(get=AsyncMock(return_value=provider))
    monkeypatch.setattr(main, "decrypt_secret", lambda ciphertext: "plain-token")

    result = asyncio.run(main.reveal_provider_api_key("provider-1", session))

    assert result == {"api_key": "plain-token"}
    session.get.assert_awaited_once_with(main.Provider, "provider-1")


def test_reveal_provider_api_key_returns_not_found_when_no_key():
    provider = SimpleNamespace(provider_type="openai", api_key_encrypted=None)
    session = SimpleNamespace(get=AsyncMock(return_value=provider))

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.reveal_provider_api_key("provider-1", session))

    assert error.value.status_code == 404
    assert error.value.detail == "No API key is saved for this provider."



def test_reveal_provider_api_key_never_exposes_github_oauth_credentials():
    provider = SimpleNamespace(
        provider_type="github",
        api_key_encrypted="encrypted-oauth-token",
    )
    session = SimpleNamespace(get=AsyncMock(return_value=provider))

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.reveal_provider_api_key("github-provider", session))

    assert error.value.status_code == 409
    assert "cannot be revealed" in error.value.detail.lower()


def test_get_workflow_diagram_returns_empty_state_when_not_saved():
    session = SimpleNamespace(get=AsyncMock(return_value=None))

    result = asyncio.run(main.get_workflow_diagram(session))

    assert result.node_ids == []
    assert result.positions == {}
    assert result.scales == {}
    assert result.connections == []
    assert result.updated_at is None


def test_save_workflow_diagram_persists_nodes_positions_sizes_and_arrows():
    agents = [
        SimpleNamespace(id="question-1", node_type="question"),
        SimpleNamespace(id="specialist-1", node_type="specialist"),
    ]
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: agents)),
        begin_nested=Mock(return_value=_NestedTransaction()),
        flush=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    payload = WorkflowDiagramUpdate(
        node_ids=["question-1", "specialist-1"],
        positions={"question-1": {"x": 80, "y": 110}, "specialist-1": {"x": 520, "y": 170}},
        scales={"question-1": 1.1, "specialist-1": 0.9},
        connections=[
            WorkflowConnection(source_id="question-1", target_id="specialist-1")
        ],
    )

    result = asyncio.run(main.save_workflow_diagram(payload, session))

    assert result.id == "workspace"
    assert result.node_ids == ["question-1", "specialist-1"]
    assert result.positions["specialist-1"]["x"] == 520
    assert result.scales["question-1"] == 1.1
    assert result.connections == [
        {
            "source_id": "question-1",
            "source_port": "output",
            "target_id": "specialist-1",
            "target_port": "input",
        }
    ]
    session.add.assert_called_once()
    session.commit.assert_awaited_once()


def test_save_workflow_diagram_allows_any_panel_to_receive_an_incoming_arrow():
    agents = [
        SimpleNamespace(id="agent-1"),
        SimpleNamespace(id="agent-2"),
    ]
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: agents)),
        begin_nested=Mock(return_value=_NestedTransaction()),
        flush=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    payload = WorkflowDiagramUpdate(
        node_ids=["agent-1", "agent-2"],
        connections=[
            WorkflowConnection(source_id="agent-2", target_id="agent-1")
        ],
    )

    result = asyncio.run(main.save_workflow_diagram(payload, session))

    assert result.connections == [
        {
            "source_id": "agent-2",
            "source_port": "output",
            "target_id": "agent-1",
            "target_port": "input",
        }
    ]
    session.commit.assert_awaited_once()


def test_deleting_agent_removes_its_saved_box_and_arrows():
    agent = SimpleNamespace(id="specialist-1")
    diagram = WorkflowDiagram(
        id="workspace",
        node_ids=["question-1", "specialist-1", "specialist-2"],
        positions={
            "question-1": {"x": 10, "y": 20},
            "specialist-1": {"x": 30, "y": 40},
            "specialist-2": {"x": 50, "y": 60},
        },
        scales={"specialist-1": 1.2},
        connections=[
            {"source_id": "question-1", "target_id": "specialist-1"},
            {"source_id": "question-1", "target_id": "specialist-2"},
            {"source_id": "specialist-1", "target_id": "specialist-2"},
        ],
    )
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[diagram, agent]),
        scalars=AsyncMock(
            side_effect=[
                SimpleNamespace(all=lambda: []),
                SimpleNamespace(all=lambda: []),
            ]
        ),
        delete=AsyncMock(),
        commit=AsyncMock(),
    )

    asyncio.run(main.delete_agent("specialist-1", session))

    assert diagram.node_ids == ["question-1", "specialist-2"]
    assert "specialist-1" not in diagram.positions
    assert "specialist-1" not in diagram.scales
    assert diagram.connections == [
        {"source_id": "question-1", "target_id": "specialist-2"}
    ]
    session.delete.assert_awaited_once_with(agent)
    session.commit.assert_awaited_once()



def test_get_workflow_diagram_returns_persisted_database_record():
    diagram = WorkflowDiagram(
        id="workspace",
        node_ids=["question-1", "specialist-1"],
        positions={"question-1": {"x": 15, "y": 25}},
        scales={"specialist-1": 1.3},
        connections=[{"source_id": "question-1", "target_id": "specialist-1"}],
    )
    session = SimpleNamespace(get=AsyncMock(return_value=diagram))

    result = asyncio.run(main.get_workflow_diagram(session))

    assert result.node_ids == ["question-1", "specialist-1"]
    assert result.positions["question-1"]["x"] == 15
    assert result.scales["specialist-1"] == 1.3
    assert result.connections[0]["target_id"] == "specialist-1"


def test_save_workflow_diagram_rejects_cycles():
    agents = [
        SimpleNamespace(id="question-1", node_type="question"),
        SimpleNamespace(id="specialist-1", node_type="specialist"),
        SimpleNamespace(id="specialist-2", node_type="specialist"),
    ]
    session = SimpleNamespace(
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: agents)),
        get=AsyncMock(return_value=None),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    # Pydantic now rejects cycles at request validation. Construct an
    # otherwise valid payload directly here to retain defensive route coverage.
    payload = WorkflowDiagramUpdate.model_construct(
        node_ids=["question-1", "specialist-1", "specialist-2"],
        positions={},
        scales={},
        connections=[
            WorkflowConnection(source_id="question-1", target_id="specialist-1"),
            WorkflowConnection(source_id="specialist-1", target_id="specialist-2"),
            WorkflowConnection(source_id="specialist-2", target_id="specialist-1"),
        ],
        auto_spawn_enabled=True,
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.save_workflow_diagram(payload, session))

    assert error.value.status_code == 400
    assert "cannot contain a cycle" in error.value.detail
    session.commit.assert_not_awaited()

def _git_linked_product(**overrides):
    values = {
        "id": "product-123",
        "name": "Example product",
        "description": "A linked source project.",
        "files": {"README.md": "# Example\\n"},
        "created_by_agent_id": None,
        "created_by_agent_name": "Agent",
        "run_id": None,
        "git_remote_repository": "acme/widget",
        "git_remote_branch": "main",
        "git_remote_sha": "a" * 40,
        "git_remote_base_files": {"README.md": "# Example\\n"},
        "git_auto_push_enabled": False,
        "git_auto_draft_pr_enabled": False,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    values.update(overrides)
    return WorkspaceProduct(**values)


def test_product_github_automation_can_be_enabled_only_with_link_and_saved_official_credential():
    product = _git_linked_product()
    provider = SimpleNamespace(
        provider_type="github",
        enabled=True,
        api_key_encrypted="encrypted-token",
        api_base="https://api.github.com",
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=product),
        scalar=AsyncMock(return_value=provider),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    payload = WorkspaceProductGitAutomationUpdate(
        git_auto_push_enabled=True,
        git_auto_draft_pr_enabled=True,
    )

    result = asyncio.run(
        main.update_workspace_product_git_automation("product-123", payload, session)
    )

    assert product.git_auto_push_enabled is True
    assert product.git_auto_draft_pr_enabled is True
    assert result.git_remote_repository == "acme/widget"
    assert result.git_auto_push_enabled is True
    assert result.git_auto_draft_pr_enabled is True
    session.commit.assert_awaited_once()


def test_product_github_automation_rejects_unlinked_product():
    product = _git_linked_product(git_remote_repository=None, git_remote_branch=None)
    session = SimpleNamespace(get=AsyncMock(return_value=product), scalar=AsyncMock())

    payload = WorkspaceProductGitAutomationUpdate(git_auto_push_enabled=True)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.update_workspace_product_git_automation("product-123", payload, session))

    assert error.value.status_code == 409
    session.scalar.assert_not_awaited()


def test_disabling_product_github_automation_does_not_need_the_saved_credential():
    product = _git_linked_product(
        git_auto_push_enabled=True,
        git_auto_draft_pr_enabled=True,
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=product),
        scalar=AsyncMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    payload = WorkspaceProductGitAutomationUpdate()

    result = asyncio.run(
        main.update_workspace_product_git_automation("product-123", payload, session)
    )

    assert result.git_auto_push_enabled is False
    assert result.git_auto_draft_pr_enabled is False
    session.scalar.assert_not_awaited()
    session.commit.assert_awaited_once()


def test_product_github_automation_rejects_non_official_api_host():
    product = _git_linked_product()
    provider = SimpleNamespace(
        provider_type="github",
        enabled=True,
        api_key_encrypted="encrypted-token",
        api_base="https://api.github.com.attacker.example",
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=product),
        scalar=AsyncMock(return_value=provider),
    )

    payload = WorkspaceProductGitAutomationUpdate(git_auto_push_enabled=True)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.update_workspace_product_git_automation("product-123", payload, session))

    assert error.value.status_code == 409
    assert "official" in error.value.detail



def test_application_auth_status_is_public_and_reports_whether_a_key_is_required(monkeypatch):
    async def make_requests():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            monkeypatch.setattr(main.settings, "app_api_key", "configured-test-key")
            required = await client.get("/api/v1/auth/status")
            monkeypatch.setattr(main.settings, "app_api_key", "")
            optional = await client.get("/api/v1/auth/status")
        return required, optional

    required, optional = asyncio.run(make_requests())

    assert required.status_code == 200
    assert required.json() == {"required": True}
    assert optional.status_code == 200
    assert optional.json() == {"required": False}


def test_application_key_check_is_protected_and_does_not_require_database(monkeypatch):
    application_key = "test-application-key-that-is-long-enough"
    monkeypatch.setattr(main.settings, "app_api_key", application_key)

    async def make_requests():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            rejected = await client.get("/api/v1/auth/check")
            accepted = await client.get(
                "/api/v1/auth/check",
                headers={"Authorization": "Bearer " + application_key},
            )
        return rejected, accepted

    rejected, accepted = asyncio.run(make_requests())

    assert rejected.status_code == 401
    assert accepted.status_code == 200
    assert accepted.json() == {"authenticated": True}



def test_get_agent_configuration_initializes_shared_workspace_record():
    session = SimpleNamespace(
        get=AsyncMock(return_value=None),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    result = asyncio.run(main.get_agent_configuration(session))

    assert result.id == "workspace"
    assert result.common_context == ""
    session.add.assert_called_once()
    session.commit.assert_awaited_once()
    session.refresh.assert_awaited_once_with(result)


def test_update_agent_configuration_saves_one_shared_context_for_all_agents():
    configuration = WorkspaceAgentConfiguration(
        id="workspace",
        common_context="Old context",
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=configuration),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    payload = WorkspaceAgentConfigurationUpdate(
        common_context="  Apply the shared quality standard.  "
    )

    result = asyncio.run(main.update_agent_configuration(payload, session))

    assert result is configuration
    assert result.common_context == "Apply the shared quality standard."
    session.get.assert_awaited_once_with(WorkspaceAgentConfiguration, "workspace")
    session.commit.assert_awaited_once()
    session.refresh.assert_awaited_once_with(configuration)



def test_agent_configuration_context_can_be_omitted_or_cleared():
    omitted_payload = main.WorkspaceAgentConfigurationUpdate()
    blank_payload = main.WorkspaceAgentConfigurationUpdate(common_context="   ")

    assert omitted_payload.common_context == ""
    assert blank_payload.common_context == ""

    configuration = WorkspaceAgentConfiguration(
        id="workspace",
        common_context="Existing shared context",
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=configuration),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )

    result = asyncio.run(
        main.update_agent_configuration(blank_payload, session)
    )

    assert result.common_context == ""
    session.commit.assert_awaited_once()


def test_kernel_readiness_endpoint_requires_application_key(monkeypatch):
    application_key = "readiness-test-application-key"
    monkeypatch.setattr(main.settings, "app_api_key", application_key)

    async def make_request():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.get("/api/v1/readiness")

    response = asyncio.run(make_request())

    assert response.status_code == 401
    assert response.json() == {"detail": "A valid application API key is required."}

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import HTTPException

from app import main
from app.models import (
    Agent, AgentIntegrationAccess, IntegrationConnection, RunRecord,
    ServiceNotification, WorkflowDiagram, WorkspaceAgentConfiguration, WorkspaceProduct,
)
from app.schemas import (
    AgentIntegrationAccessUpsert, IntegrationCreate, WorkflowConnection, WorkflowDiagramUpdate,
    WorkspaceAgentConfigurationUpdate, WorkspaceProductGitAutomationUpdate,
)


def test_reveal_provider_api_key_decrypts_saved_credential(monkeypatch):
    provider = SimpleNamespace(api_key_encrypted="encrypted-token")
    session = SimpleNamespace(get=AsyncMock(return_value=provider))
    monkeypatch.setattr(main, "decrypt_secret", lambda ciphertext: "plain-token")

    result = asyncio.run(main.reveal_provider_api_key("provider-1", session))

    assert result == {"api_key": "plain-token"}
    session.get.assert_awaited_once_with(main.Provider, "provider-1")


def test_reveal_provider_api_key_returns_not_found_when_no_key():
    provider = SimpleNamespace(api_key_encrypted=None)
    session = SimpleNamespace(get=AsyncMock(return_value=provider))

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.reveal_provider_api_key("provider-1", session))

    assert error.value.status_code == 404
    assert error.value.detail == "No API key is saved for this provider."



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
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: agents)),
        get=AsyncMock(return_value=None),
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
        {"source_id": "question-1", "target_id": "specialist-1"}
    ]
    session.add.assert_called_once()
    session.commit.assert_awaited_once()


def test_save_workflow_diagram_allows_any_panel_to_receive_an_incoming_arrow():
    agents = [
        SimpleNamespace(id="agent-1"),
        SimpleNamespace(id="agent-2"),
    ]
    session = SimpleNamespace(
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: agents)),
        get=AsyncMock(return_value=None),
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
        {"source_id": "agent-2", "target_id": "agent-1"}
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
        get=AsyncMock(side_effect=[agent, diagram]),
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
    payload = WorkflowDiagramUpdate(
        node_ids=["question-1", "specialist-1", "specialist-2"],
        connections=[
            WorkflowConnection(source_id="question-1", target_id="specialist-1"),
            WorkflowConnection(source_id="specialist-1", target_id="specialist-2"),
            WorkflowConnection(source_id="specialist-2", target_id="specialist-1"),
        ],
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


def test_approving_agent_plugin_access_resolves_request_and_resumes_paused_run(monkeypatch):
    async def scenario():
        integration = IntegrationConnection(
            id="integration-1",
            name="Mail service",
            base_url="https://mail.example.com",
            connector_type="mcp",
            mcp_tools=[
                {
                    "name": "search_mail",
                    "annotations": {"readOnlyHint": True},
                },
                {
                    "name": "send_mail",
                    "annotations": {"readOnlyHint": False},
                },
            ],
        )
        agent = Agent(
            id="agent-1",
            name="Mail assistant",
            model="stub/model",
            system_prompt="Test",
        )
        access = AgentIntegrationAccess(
            id="access-1",
            integration_id=integration.id,
            agent_id=agent.id,
            allowed_operations=["search_mail"],
            requested_operations=["send_mail"],
            authorization_status="approved",
            allow_write=False,
            require_approval=True,
            enabled=True,
        )
        notification = ServiceNotification(
            id="notification-1",
            run_id="run-1",
            service=f"integration-permission:{integration.id}:{agent.id}",
            title="Authorize mail",
            message="Select allowed tools.",
            status="active",
            login_path="/?tab=integrations",
        )
        scalars_results = [
            SimpleNamespace(all=lambda: []),
            SimpleNamespace(all=lambda: [notification]),
        ]
        session = SimpleNamespace(
            get=AsyncMock(side_effect=[integration, agent]),
            scalar=AsyncMock(return_value=access),
            scalars=AsyncMock(side_effect=scalars_results),
            commit=AsyncMock(),
            refresh=AsyncMock(),
        )
        resumed = []
        monkeypatch.setattr(main, "schedule_paused_run_resume", lambda run_id: resumed.append(run_id))

        result = await main.set_agent_integration_access(
            integration.id,
            agent.id,
            AgentIntegrationAccessUpsert(
                allowed_operations=["send_mail"],
                allow_write=True,
                enabled=True,
                authorization_status="approved",
            ),
            session,
        )

        assert result.authorization_status == "approved"
        assert set(result.allowed_operations) == {"search_mail", "send_mail"}
        assert result.enabled is True
        assert result.allow_write is True
        assert notification.status == "resolved"
        assert resumed == ["run-1"]
        session.commit.assert_awaited_once()

    asyncio.run(scenario())


def test_denied_important_plugin_permission_preserves_basic_access_and_fails_paused_run():
    async def scenario():
        integration = IntegrationConnection(
            id="integration-2",
            name="Mail service",
            base_url="https://mail.example.com",
            connector_type="mcp",
            mcp_tools=[
                {
                    "name": "search_mail",
                    "annotations": {"readOnlyHint": True},
                },
                {
                    "name": "send_mail",
                    "annotations": {"readOnlyHint": False},
                },
            ],
        )
        agent = Agent(
            id="agent-2",
            name="Mail assistant",
            model="stub/model",
            system_prompt="Test",
        )
        access = AgentIntegrationAccess(
            id="access-2",
            integration_id=integration.id,
            agent_id=agent.id,
            allowed_operations=["search_mail"],
            requested_operations=["send_mail"],
            authorization_status="approved",
            allow_write=False,
            require_approval=True,
            enabled=True,
        )
        notification = ServiceNotification(
            id="notification-2",
            run_id="run-2",
            service=f"integration-permission:{integration.id}:{agent.id}",
            title="Authorize mail",
            message="Select allowed tools.",
            status="active",
            login_path="/?tab=integrations",
        )
        run = RunRecord(
            id="run-2",
            prompt="Search mail",
            strategy="single",
            status="waiting_for_connection",
            execution_state={"pending": "tool call"},
        )
        session = SimpleNamespace(
            get=AsyncMock(side_effect=[integration, agent, run]),
            scalar=AsyncMock(return_value=access),
            scalars=AsyncMock(side_effect=[
                SimpleNamespace(all=lambda: []),
                SimpleNamespace(all=lambda: [notification]),
            ]),
            commit=AsyncMock(),
            refresh=AsyncMock(),
        )

        result = await main.set_agent_integration_access(
            integration.id,
            agent.id,
            AgentIntegrationAccessUpsert(
                allowed_operations=[],
                allow_write=False,
                enabled=False,
                authorization_status="denied",
            ),
            session,
        )

        assert result.authorization_status == "approved"
        assert result.allowed_operations == ["search_mail"]
        assert result.enabled is True
        assert result.allow_write is False
        assert result.requested_operations == []
        assert notification.status == "resolved"
        assert run.status == "failed"
        assert "no external plugin operation was executed" in run.result.lower()
        assert run.execution_state is None
        session.commit.assert_awaited_once()

    asyncio.run(scenario())


def test_user_connecting_agent_discovered_api_reuses_plugin_without_changing_agent_grants(monkeypatch):
    async def scenario():
        spec = {
            "openapi": "3.0.3",
            "info": {"title": "Mail service", "version": "1.0.0"},
            "servers": [{"url": "https://mail.example.com/v1"}],
            "paths": {
                "/messages": {
                    "get": {
                        "operationId": "list_messages",
                        "summary": "List messages",
                        "responses": {"200": {"description": "OK"}},
                    }
                }
            },
        }
        integration = main.IntegrationConnection(
            id="agent-discovered-mail",
            name="Mail service",
            base_url="https://mail.example.com/v1",
            connector_type="openapi",
            openapi_spec=spec,
            registry_name="apis.guru:mail.example:mail-service",
            connection_status="connected",
            auth_type="none",
            credential_encrypted=None,
            credential_header="Authorization",
            credential_prefix="Bearer ",
            allow_private_network=False,
            enabled=True,
            created_at=datetime.now(timezone.utc),
        )
        access = AgentIntegrationAccess(
            id="agent-mail-access",
            integration_id=integration.id,
            agent_id="mail-agent",
            allowed_operations=["list_messages"],
            requested_operations=[],
            authorization_status="approved",
            allow_write=False,
            require_approval=True,
            enabled=True,
        )
        session = SimpleNamespace(
            scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [integration])),
            add=Mock(),
            commit=AsyncMock(),
            refresh=AsyncMock(),
        )
        monkeypatch.setattr(main, "encrypt_secret", lambda secret: "encrypted-user-mail-token")

        result = await main.create_integration(
            IntegrationCreate(
                name="My mail plugin",
                base_url="https://mail.example.com/v1/",
                openapi_spec=spec,
                auth_type="bearer",
                credential="user-mail-token",
            ),
            session,
        )

        assert result.id == integration.id
        assert integration.name == "My mail plugin"
        assert integration.registry_name == "apis.guru:mail.example:mail-service"
        assert integration.auth_type == "bearer"
        assert integration.credential_encrypted == "encrypted-user-mail-token"
        assert access.authorization_status == "approved"
        assert access.allowed_operations == ["list_messages"]
        session.add.assert_not_called()
        session.commit.assert_awaited_once()

    asyncio.run(scenario())

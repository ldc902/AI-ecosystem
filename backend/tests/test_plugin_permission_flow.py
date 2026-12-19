import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import main
from app.schemas import (
    AgentIntegrationAccessUpsert,
    IntegrationCreate,
    IntegrationCredentialUpdate,
    RunCreate,
    ToolActionDecision,
)


def _pending_action(connector_type: str):
    operation_id = "create_task" if connector_type == "mcp" else "sendMessage"
    return SimpleNamespace(
        id="action-one",
        run_id=None,
        invocation_fingerprint="f" * 64,
        status="pending_permission",
        agent_id="agent-one",
        agent_name="Agent One",
        integration_id="plugin-one",
        integration_name="Shared plugin",
        operation_id=operation_id,
        tool_name="plugin_tool",
        http_method="MCP" if connector_type == "mcp" else "POST",
        path="https://api.example.com/mcp" if connector_type == "mcp" else "/messages",
        arguments={"title": "test"},
        approval_note=None,
        result=None,
        error=None,
        completed_at=None,
    )


def _session(action, integration, access, run=None):
    scalar_results = (
        [action.run_id, run, action, access]
        if action.run_id
        else [None, action, access]
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=integration),
        scalar=AsyncMock(side_effect=scalar_results),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    return session


def test_owner_can_approve_a_write_once_without_saving_future_permission(monkeypatch):
    action = _pending_action("mcp")
    integration = SimpleNamespace(
        id="plugin-one",
        enabled=True,
        connection_status="connected",
        connector_type="mcp",
        mcp_tools=[{
            "name": "create_task",
            "description": "Create a task",
            "annotations": {"readOnlyHint": False},
            "input_schema": {"type": "object"},
        }],
        remote_url="https://api.example.com/mcp",
        base_url="https://api.example.com/mcp",
        remote_config={"headers": {}, "protocol_version": "2025-11-25"},
        credential_encrypted=None,
    )
    access = SimpleNamespace(
        allowed_operations=["create_task"],
        allowed_write_operations=[],
        allow_write=False,
        updated_at=None,
    )
    session = _session(action, integration, access)
    called = []

    async def fake_call(url, name, arguments, headers, **kwargs):
        called.append((url, name, arguments))
        return {"isError": False, "content": [{"text": "created"}]}

    monkeypatch.setattr(main, "call_mcp_tool", fake_call)
    result = asyncio.run(main.decide_tool_action(
        "action-one",
        ToolActionDecision(approved=True),
        session,
    ))

    assert result.status == "executed"
    assert called == [("https://api.example.com/mcp", "create_task", {"title": "test"})]
    assert access.allowed_write_operations == []
    assert access.allow_write is False
    locked_action_query = session.scalar.await_args_list[1].args[0]
    assert locked_action_query._for_update_arg is not None
    assert session.commit.await_count == 2


def test_owner_can_save_one_openapi_operation_grant_for_one_agent(monkeypatch):
    action = _pending_action("openapi")
    integration = SimpleNamespace(
        id="plugin-one",
        enabled=True,
        connection_status="connected",
        connector_type="openapi",
        openapi_spec={
            "openapi": "3.0.3",
            "info": {"title": "Shared plugin", "version": "1.0.0"},
            "paths": {
                "/messages": {
                    "post": {
                        "operationId": "sendMessage",
                        "summary": "Send a message",
                    }
                }
            },
        },
        base_url="https://api.example.com",
        credential_encrypted=None,
    )
    access = SimpleNamespace(
        allowed_operations=["sendMessage"],
        allowed_write_operations=[],
        allow_write=False,
        updated_at=None,
    )
    session = _session(action, integration, access)
    called = []

    async def fake_execute(connection, operation, arguments, credential):
        called.append((operation["operation_id"], arguments))
        return {"status_code": 201, "data": {"created": True}}

    monkeypatch.setattr(main, "execute_openapi_operation", fake_execute)
    result = asyncio.run(main.decide_tool_action(
        "action-one",
        ToolActionDecision(approved=True, persist_operation_permission=True),
        session,
    ))

    assert result.status == "executed"
    assert called == [("sendMessage", {"title": "test"})]
    assert access.allowed_write_operations == ["sendMessage"]
    assert access.allow_write is False
    assert session.commit.await_count == 2


def _paused_run(action):
    saved_request = RunCreate(
        agent_ids=["agent-one"],
        connections=[],
    ).model_dump(mode="json")
    return SimpleNamespace(
        id="run-one",
        status="waiting_for_tool_approval",
        execution_state={
            "version": 1,
            "request": saved_request,
            "completed_agent_ids": [],
            "outputs": {},
            "handoffs": {},
            "current_agent_id": "agent-one",
            "current_agent_state": {
                "tool_history": [],
                "pending_tool_calls": [
                    {"name": "plugin_tool", "arguments": "{}"}
                ],
                "pending_tool_calls_counted": 0,
            },
            "pending_tool_approval_action_id": action.id,
        },
        result="Waiting for workspace owner approval.",
        completed_at=None,
        execution_lease_token="expired-worker-token",
        execution_lease_expires_at=None,
    )


def test_run_bound_owner_approval_queues_original_workflow_without_persisting_permission(monkeypatch):
    action = _pending_action("mcp")
    action.run_id = "run-one"
    run = _paused_run(action)
    integration = SimpleNamespace(
        id="plugin-one",
        enabled=True,
        connection_status="connected",
        connector_type="mcp",
        mcp_tools=[{
            "name": "create_task",
            "description": "Create a task",
            "annotations": {"readOnlyHint": False},
            "input_schema": {"type": "object"},
        }],
        remote_url="https://api.example.com/mcp",
        base_url="https://api.example.com/mcp",
        remote_config={"headers": {}, "protocol_version": "2025-11-25"},
        credential_encrypted=None,
    )
    access = SimpleNamespace(
        allowed_operations=["create_task"],
        allowed_write_operations=[],
        allow_write=False,
        updated_at=None,
    )
    session = _session(action, integration, access, run=run)
    scheduled = []
    dispatched = []

    async def fake_call(*args, **kwargs):
        dispatched.append((args, kwargs))
        return {"isError": False, "content": [{"text": "created"}]}

    monkeypatch.setattr(main, "call_mcp_tool", fake_call)
    monkeypatch.setattr(main, "_validate_workflow_request", AsyncMock(return_value="valid"))
    monkeypatch.setattr(main, "schedule_queued_run", lambda run_id, request: scheduled.append((run_id, request)))

    result = asyncio.run(main.decide_tool_action(
        "action-one",
        ToolActionDecision(approved=True),
        session,
    ))

    assert result.status == "authorized"
    assert action.invocation_fingerprint == "f" * 64
    assert access.allowed_write_operations == []
    assert access.allow_write is False
    assert run.status == "queued"
    assert "pending_tool_approval_action_id" not in run.execution_state
    assert scheduled and scheduled[0][0] == "run-one"
    assert scheduled[0][1].agent_ids == ["agent-one"]
    assert dispatched == []
    assert session.commit.await_count == 1
    assert session.scalar.await_args_list[1].args[0]._for_update_arg is not None
    assert session.scalar.await_args_list[2].args[0]._for_update_arg is not None


def test_run_bound_owner_denial_resumes_agent_with_recorded_decision(monkeypatch):
    action = _pending_action("openapi")
    action.run_id = "run-one"
    run = _paused_run(action)
    session = _session(action, None, None, run=run)
    scheduled = []
    monkeypatch.setattr(main, "_validate_workflow_request", AsyncMock(return_value="valid"))
    monkeypatch.setattr(main, "schedule_queued_run", lambda run_id, request: scheduled.append((run_id, request)))

    result = asyncio.run(main.decide_tool_action(
        "action-one",
        ToolActionDecision(approved=False, note="Do not send this."),
        session,
    ))

    assert result.status == "denied"
    assert result.result == "The workspace owner denied this action."
    assert run.status == "queued"
    assert scheduled and scheduled[0][0] == "run-one"
    assert session.commit.await_count == 1


def _scalar_rows(items):
    return SimpleNamespace(all=lambda: list(items))


def test_deleting_integration_revokes_pending_permission_and_resumes_paused_run(monkeypatch):
    action = _pending_action("mcp")
    action.run_id = "run-one"
    run = _paused_run(action)
    integration = SimpleNamespace(id="plugin-one")
    session = SimpleNamespace(
        get=AsyncMock(return_value=integration),
        scalars=AsyncMock(side_effect=[_scalar_rows([]), _scalar_rows([action])]),
        scalar=AsyncMock(side_effect=[run, action]),
        delete=AsyncMock(),
        commit=AsyncMock(),
    )
    scheduled = []
    monkeypatch.setattr(main, "_validate_workflow_request", AsyncMock(return_value="valid"))
    monkeypatch.setattr(
        main,
        "schedule_queued_run",
        lambda run_id, request: scheduled.append((run_id, request)),
    )

    result = asyncio.run(main.delete_integration("plugin-one", session))

    assert result.status_code == 204
    assert action.status == "revoked"
    assert "Integration was deleted" in action.error
    assert run.status == "queued"
    assert scheduled and scheduled[0][0] == "run-one"
    assert session.commit.await_count == 1
    session.delete.assert_awaited_once_with(integration)
    # Lock order is run first, then the affected action.
    assert session.scalar.await_args_list[0].args[0]._for_update_arg is not None
    assert session.scalar.await_args_list[1].args[0]._for_update_arg is not None


def test_revoking_agent_operation_access_resumes_exact_paused_workflow(monkeypatch):
    action = _pending_action("openapi")
    action.run_id = "run-one"
    run = _paused_run(action)
    integration = SimpleNamespace(id="plugin-one")
    agent = SimpleNamespace(id="agent-one")
    access = SimpleNamespace(
        id="access-one",
        allowed_operations=["create_task"],
        allowed_write_operations=[],
        allow_write=False,
        permissions_initialized=True,
        updated_at=None,
    )
    session = SimpleNamespace(
        get=AsyncMock(side_effect=[integration, agent]),
        scalar=AsyncMock(side_effect=[access, run, action]),
        scalars=AsyncMock(return_value=_scalar_rows([action])),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    scheduled = []
    monkeypatch.setattr(main, "integration_operation_ids", lambda _: {"create_task"})
    monkeypatch.setattr(main, "integration_write_operation_ids", lambda _: {"create_task"})
    monkeypatch.setattr(main, "_validate_workflow_request", AsyncMock(return_value="valid"))
    monkeypatch.setattr(
        main,
        "schedule_queued_run",
        lambda run_id, request: scheduled.append((run_id, request)),
    )

    result = asyncio.run(main.set_agent_integration_access(
        "plugin-one",
        "agent-one",
        AgentIntegrationAccessUpsert(
            allowed_operations=[],
            allowed_write_operations=[],
            allow_write=False,
        ),
        session,
    ))

    assert result is access
    assert action.status == "revoked"
    assert "permissions changed" in action.error
    assert run.status == "queued"
    assert scheduled and scheduled[0][0] == "run-one"
    assert scheduled[0][1].agent_ids == ["agent-one"]
    assert session.commit.await_count == 1
    assert session.scalar.await_args_list[1].args[0]._for_update_arg is not None
    assert session.scalar.await_args_list[2].args[0]._for_update_arg is not None


def test_deleting_agent_revokes_pending_permission_and_fails_paused_run():
    action = _pending_action("mcp")
    action.run_id = "run-one"
    run = _paused_run(action)
    agent = SimpleNamespace(id="agent-one")
    diagram = SimpleNamespace(
        node_ids=[],
        positions={},
        scales={},
        connections=[],
        updated_at=None,
    )
    session = SimpleNamespace(
        get=AsyncMock(),
        scalars=AsyncMock(side_effect=[_scalar_rows([]), _scalar_rows([action])]),
        scalar=AsyncMock(side_effect=[diagram, agent, run, action]),
        delete=AsyncMock(),
        commit=AsyncMock(),
    )

    result = asyncio.run(main.delete_agent("agent-one", session))

    assert result.status_code == 204
    assert action.status == "revoked"
    assert "Agent was deleted" in action.error
    assert run.status == "failed"
    assert "agent was deleted" in run.result.lower()
    assert run.completed_at is not None
    assert session.commit.await_count == 1
    session.delete.assert_awaited_once_with(agent)



@pytest.mark.parametrize(
    ("enabled", "replace_spec", "replace_credentials", "reset_write_grants"),
    [
        (False, False, False, False),
        (True, True, False, True),
        (True, False, True, True),
    ],
)
def test_integration_reconfiguration_revokes_pending_action_and_resumes_run(
    monkeypatch, enabled, replace_spec, replace_credentials, reset_write_grants
):
    action = _pending_action("openapi")
    action.run_id = "run-one"
    run = _paused_run(action)
    old_spec = {
        "openapi": "3.0.3",
        "info": {"title": "Shared plugin", "version": "1.0.0"},
        "paths": {
            "/messages": {
                "post": {"operationId": "sendMessage", "summary": "Send a message"}
            }
        },
    }
    new_spec = (
        {
            "openapi": "3.0.3",
            "info": {"title": "Shared plugin", "version": "2.0.0"},
            "paths": {
                "/messages": {
                    "post": {"operationId": "sendMessage", "summary": "Send a message"}
                }
            },
        }
        if replace_spec else old_spec
    )
    integration = SimpleNamespace(
        id="plugin-one",
        name="Shared plugin",
        base_url="https://api.example.com",
        connector_type="openapi",
        openapi_spec=old_spec,
        auth_type="none",
        credential_encrypted=None,
        credential_header="Authorization",
        credential_prefix="Bearer ",
        allow_private_network=False,
        enabled=True,
        connection_status="connected",
        last_connected_at=None,
        updated_at=None,
    )
    access = SimpleNamespace(
        agent_id="agent-one",
        allowed_write_operations=["sendMessage"],
        allow_write=True,
        permissions_initialized=True,
        updated_at=None,
    )
    scalar_rows = [_scalar_rows([action])]
    if reset_write_grants:
        scalar_rows.append(_scalar_rows([access]))
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[integration, run, action]),
        scalars=AsyncMock(side_effect=scalar_rows),
        flush=AsyncMock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    scheduled = []
    monkeypatch.setattr(main, "validate_openapi_spec", lambda _: [])
    monkeypatch.setattr(main, "ensure_workspace_agent_accesses", AsyncMock())
    monkeypatch.setattr(main, "integration_output", lambda _: "integration-output")
    monkeypatch.setattr(main, "_validate_workflow_request", AsyncMock(return_value="valid"))
    monkeypatch.setattr(main, "encrypt_secret", lambda _: "encrypted-new-credential")
    monkeypatch.setattr(
        main,
        "schedule_queued_run",
        lambda run_id, request: scheduled.append((run_id, request)),
    )

    payload = IntegrationCreate(
        name="Shared plugin",
        base_url="https://api.example.com",
        openapi_spec=new_spec,
        auth_type="bearer" if replace_credentials else "none",
        credential="new-account-secret" if replace_credentials else None,
        enabled=enabled,
    )
    result = asyncio.run(main.create_integration(payload, session))

    assert result == "integration-output"
    assert action.status == "revoked"
    assert action.invocation_fingerprint is None
    assert "configuration changed" in action.error
    assert run.status == "queued"
    assert scheduled and scheduled[0][0] == "run-one"
    assert integration.enabled is enabled
    if reset_write_grants:
        assert access.allowed_write_operations == []
        assert access.allow_write is False
    else:
        assert access.allowed_write_operations == ["sendMessage"]
        assert access.allow_write is True


def test_reconnecting_credentials_revokes_pending_approval_and_saved_write_grants(monkeypatch):
    action = _pending_action("openapi")
    action.run_id = "run-one"
    run = _paused_run(action)
    integration = SimpleNamespace(
        id="plugin-one",
        auth_type="bearer",
        credential_header="Authorization",
        credential_prefix="Bearer ",
        connection_status="needs_auth",
        enabled=False,
        last_connected_at=None,
        updated_at=None,
    )
    access = SimpleNamespace(
        agent_id="agent-one",
        allowed_write_operations=["sendMessage"],
        allow_write=True,
        permissions_initialized=True,
        updated_at=None,
    )
    session = SimpleNamespace(
        get=AsyncMock(return_value=integration),
        scalars=AsyncMock(side_effect=[
            _scalar_rows([]),
            _scalar_rows([action]),
            _scalar_rows([access]),
        ]),
        scalar=AsyncMock(side_effect=[run, action]),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    queued = []
    paused = []
    monkeypatch.setattr(main, "encrypt_secret", lambda _: "encrypted-new-credential")
    monkeypatch.setattr(main, "integration_output", lambda _: "integration-output")
    monkeypatch.setattr(main, "_validate_workflow_request", AsyncMock(return_value="valid"))
    monkeypatch.setattr(
        main,
        "schedule_queued_run",
        lambda run_id, request: queued.append((run_id, request)),
    )
    monkeypatch.setattr(main, "schedule_paused_run_resume", lambda run_id: paused.append(run_id))

    result = asyncio.run(main.reconnect_integration_credential(
        "plugin-one",
        IntegrationCredentialUpdate(
            auth_type="bearer",
            credential="new-account-secret",
        ),
        session,
    ))

    assert result == "integration-output"
    assert action.status == "revoked"
    assert "credentials changed" in action.error
    assert run.status == "queued"
    assert queued and queued[0][0] == "run-one"
    assert paused == []
    assert access.allowed_write_operations == []
    assert access.allow_write is False


def test_integration_reconfiguration_revokes_authorized_queued_action_before_dispatch():
    action = _pending_action("openapi")
    action.run_id = "run-one"
    action.status = "authorized"
    run = _paused_run(action)
    run.status = "queued"
    run.execution_state.pop("pending_tool_approval_action_id", None)
    session = SimpleNamespace(
        scalars=AsyncMock(return_value=_scalar_rows([action])),
        scalar=AsyncMock(side_effect=[run, action]),
    )

    resumed = asyncio.run(main._revoke_pending_integration_actions(
        session,
        "plugin-one",
        "Integration configuration changed before dispatch.",
    ))

    assert action.status == "revoked"
    assert action.invocation_fingerprint is None
    assert "configuration changed" in action.error
    assert run.status == "queued"
    assert resumed == []
    # The run lock is acquired before the action lock, so a worker cannot
    # dispatch the one-time authorization concurrently with this revocation.
    assert session.scalar.await_args_list[0].args[0]._for_update_arg is not None
    assert session.scalar.await_args_list[1].args[0]._for_update_arg is not None


def test_deleting_agent_fails_queued_run_with_undispatched_authorization():
    action = _pending_action("openapi")
    action.run_id = "run-one"
    action.status = "authorized"
    run = _paused_run(action)
    run.status = "queued"
    run.execution_state.pop("pending_tool_approval_action_id", None)
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[run, action]),
    )

    resumed = asyncio.run(main._revoke_pending_tool_actions(
        session,
        [action],
        "Agent was deleted before the authorized connector action was dispatched.",
        agent_deleted=True,
    ))

    assert action.status == "revoked"
    assert action.invocation_fingerprint is None
    assert run.status == "failed"
    assert "agent was deleted" in run.result.lower()
    assert run.completed_at is not None
    assert resumed == []


@pytest.mark.parametrize(
    ("connected", "reason"),
    [
        (True, "GitHub OAuth credentials changed while this action was awaiting owner approval."),
        (False, "GitHub was disconnected while this action was awaiting owner approval."),
    ],
)
def test_github_oauth_identity_change_revokes_approval_and_resets_write_grants(
    monkeypatch, connected, reason
):
    action = _pending_action("openapi")
    action.integration_id = "github-oauth"
    action.run_id = "run-one"
    run = _paused_run(action)
    integration = SimpleNamespace(
        id="github-oauth",
        name="GitHub account",
        connector_type="oauth",
        base_url="https://api.github.com",
        enabled=not connected,
        connection_status="disconnected" if connected else "connected",
        updated_at=None,
    )
    access = SimpleNamespace(
        agent_id="agent-one",
        allowed_write_operations=["push", "merge_pull_request"],
        allow_write=True,
        permissions_initialized=True,
        updated_at=None,
    )
    session = SimpleNamespace(
        scalars=AsyncMock(side_effect=[
            _scalar_rows([integration]),
            _scalar_rows([action]),
            _scalar_rows([access]),
        ]),
        scalar=AsyncMock(side_effect=[run, action]),
    )
    monkeypatch.setattr(main, "_validate_workflow_request", AsyncMock(return_value="valid"))

    resumed = asyncio.run(main._invalidate_github_oauth_integration(
        session,
        connected=connected,
        reason=reason,
    ))

    assert integration.enabled is connected
    assert integration.connection_status == ("connected" if connected else "disconnected")
    assert action.status == "revoked"
    assert action.invocation_fingerprint is None
    assert action.error == reason
    assert run.status == "queued"
    assert resumed and resumed[0][0] == "run-one"
    assert access.allowed_write_operations == []
    assert access.allow_write is False

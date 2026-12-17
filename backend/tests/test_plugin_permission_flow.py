import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app import main
from app.schemas import RunCreate, ToolActionDecision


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

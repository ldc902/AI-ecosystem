import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app import main
from app.schemas import ToolActionDecision


def _pending_action(connector_type: str):
    operation_id = "create_task" if connector_type == "mcp" else "sendMessage"
    return SimpleNamespace(
        id="action-one",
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


def _session(action, integration, access):
    session = SimpleNamespace(
        get=AsyncMock(side_effect=[action, integration]),
        scalar=AsyncMock(return_value=access),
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
        enabled=True,
        allowed_operations=["create_task"],
        allowed_write_operations=[],
        allow_write=False,
        require_approval=True,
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
    session.commit.assert_awaited_once()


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
        enabled=True,
        allowed_operations=["sendMessage"],
        allowed_write_operations=[],
        allow_write=False,
        require_approval=True,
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
    assert access.require_approval is False
    session.commit.assert_awaited_once()

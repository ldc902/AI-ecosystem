import asyncio
from unittest.mock import AsyncMock, Mock

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, AgentIntegrationAccess, Base, IntegrationConnection


def _integration_database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _registry_server(*, version="2.0", endpoint="https://mcp.example.com/server", headers=None):
    return {
        "name": "example/projects",
        "title": "Example Projects",
        "version": version,
        "endpoint": endpoint,
        "headers": list(headers or []),
        "variables": {},
    }


def _mcp_tools():
    return [
        {
            "name": "list_projects",
            "description": "List projects",
            "annotations": {"readOnlyHint": True},
            "input_schema": {"type": "object", "properties": {}},
        },
        {
            "name": "delete_project",
            "description": "Delete a project",
            "annotations": {"destructiveHint": True},
            "input_schema": {"type": "object", "properties": {}},
        },
    ]


async def _seed_integration(session, *, version="1.0", credential="encrypted-token", tools=None):
    agent = Agent(
        id="agent-one",
        name="Research agent",
        query="Research projects",
        model="test/provider-model",
        system_prompt="You research projects.",
    )
    integration = IntegrationConnection(
        id="mcp-one",
        name="Example Projects",
        base_url="https://mcp.example.com/server",
        connector_type="mcp",
        remote_url="https://mcp.example.com/server",
        registry_name="example/projects",
        registry_version=version,
        remote_config={"headers": {}, "protocol_version": "2026-07-28"},
        mcp_tools=tools or [
            {
                "name": "list_projects",
                "description": "List projects",
                "annotations": {"readOnlyHint": True},
                "input_schema": {"type": "object", "properties": {}},
            },
            {
                "name": "create_project",
                "description": "Create a project",
                "annotations": {"destructiveHint": True},
                "input_schema": {"type": "object", "properties": {}},
            },
        ],
        connection_status="connected",
        auth_type="bearer" if credential else "none",
        credential_encrypted=credential,
        credential_header="Authorization",
        credential_prefix="Bearer ",
        allow_private_network=False,
        enabled=True,
    )
    access = AgentIntegrationAccess(
        id="access-one",
        agent_id=agent.id,
        integration_id=integration.id,
        allowed_operations=["list_projects", "create_project"],
        allowed_write_operations=["create_project"],
        allow_write=False,
        permissions_initialized=True,
    )
    session.add_all([agent, integration, access])
    await session.commit()
    return agent, integration, access


def test_mcp_registry_refresh_updates_inventory_and_revokes_stale_write_grants(monkeypatch):
    async def scenario():
        engine, sessions = _integration_database()
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            async with sessions() as session:
                _, integration, _ = await _seed_integration(session)
                monkeypatch.setattr(main, "decrypt_secret", lambda value: "saved-secret")
                monkeypatch.setattr(main, "get_mcp_registry_server", AsyncMock(return_value=_registry_server()))
                monkeypatch.setattr(
                    main,
                    "resolve_remote_configuration",
                    Mock(return_value=(
                        "https://mcp.example.com/server",
                        {"Authorization": "Bearer saved-secret", "X-Tenant": "workspace-default"},
                    )),
                )
                monkeypatch.setattr(
                    main,
                    "initialize_mcp_server",
                    AsyncMock(return_value=(
                        _mcp_tools(),
                        {
                            "protocol_version": "2026-07-28",
                            "headers": {
                                "Authorization": "Bearer saved-secret",
                                "X-Tenant": "workspace-default",
                            },
                            "server_instructions": "Use project tools.",
                        },
                    )),
                )
                revoke = AsyncMock(return_value=[])
                monkeypatch.setattr(main, "_revoke_pending_integration_actions", revoke)

                result = await main.refresh_mcp_integration(integration.id, session)

                assert result.connection_status == "connected"
                assert result.registry_version == "2.0"
                assert result.operation_ids == ["list_projects", "delete_project"]
                assert result.last_health_check_at is not None
                assert result.last_health_error is None
                revoke.assert_awaited_once()

                refreshed = await session.get(IntegrationConnection, integration.id)
                assert refreshed.remote_config["headers"] == {"X-Tenant": "workspace-default"}
                assert "Authorization" not in refreshed.remote_config["headers"]
                assert refreshed.mcp_tools == _mcp_tools()

                access = await session.scalar(
                    select(AgentIntegrationAccess).where(
                        AgentIntegrationAccess.integration_id == integration.id,
                        AgentIntegrationAccess.agent_id == "agent-one",
                    )
                )
                assert access.allowed_operations == ["list_projects"]
                assert access.allowed_write_operations == []
                assert access.allow_write is False
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_unchanged_mcp_registry_refresh_preserves_existing_per_agent_write_grants(monkeypatch):
    async def scenario():
        engine, sessions = _integration_database()
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            tools = [
                {
                    "name": "list_projects",
                    "description": "List projects",
                    "annotations": {"readOnlyHint": True},
                    "input_schema": {"type": "object", "properties": {}},
                },
                {
                    "name": "create_project",
                    "description": "Create a project",
                    "annotations": {"destructiveHint": True},
                    "input_schema": {"type": "object", "properties": {}},
                },
            ]
            async with sessions() as session:
                _, integration, _ = await _seed_integration(session, version="1.0", tools=tools)
                monkeypatch.setattr(main, "decrypt_secret", lambda value: "saved-secret")
                monkeypatch.setattr(
                    main,
                    "get_mcp_registry_server",
                    AsyncMock(return_value=_registry_server(version="1.0")),
                )
                monkeypatch.setattr(
                    main,
                    "resolve_remote_configuration",
                    Mock(return_value=(
                        "https://mcp.example.com/server",
                        {"Authorization": "Bearer saved-secret"},
                    )),
                )
                monkeypatch.setattr(
                    main,
                    "initialize_mcp_server",
                    AsyncMock(return_value=(tools, {"protocol_version": "2026-07-28", "headers": {}})),
                )
                revoke = AsyncMock(return_value=[])
                reset = AsyncMock()
                monkeypatch.setattr(main, "_revoke_pending_integration_actions", revoke)
                monkeypatch.setattr(main, "_reset_integration_write_grants", reset)

                result = await main.refresh_mcp_integration(integration.id, session)

                assert result.connection_status == "connected"
                assert result.registry_version == "1.0"
                revoke.assert_not_awaited()
                reset.assert_not_awaited()

                access = await session.scalar(
                    select(AgentIntegrationAccess).where(
                        AgentIntegrationAccess.integration_id == integration.id,
                        AgentIntegrationAccess.agent_id == "agent-one",
                    )
                )
                assert access.allowed_operations == ["list_projects", "create_project"]
                assert access.allowed_write_operations == ["create_project"]
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_mcp_registry_refresh_marks_missing_required_secret_without_replacing_cached_tools(monkeypatch):
    async def scenario():
        engine, sessions = _integration_database()
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            cached_tools = _mcp_tools()
            async with sessions() as session:
                _, integration, _ = await _seed_integration(
                    session, version="1.0", credential=None, tools=cached_tools
                )
                monkeypatch.setattr(
                    main,
                    "get_mcp_registry_server",
                    AsyncMock(return_value=_registry_server(headers=[{
                        "name": "X-Workspace-Token",
                        "isRequired": True,
                        "isSecret": True,
                    }])),
                )
                monkeypatch.setattr(
                    main,
                    "resolve_remote_configuration",
                    Mock(return_value=("https://mcp.example.com/server", {})),
                )
                initialize = AsyncMock()
                monkeypatch.setattr(main, "initialize_mcp_server", initialize)

                result = await main.refresh_mcp_integration(integration.id, session)

                assert result.connection_status == "needs_auth"
                assert result.last_health_error == "A required MCP connection credential is missing."
                initialize.assert_not_awaited()
                refreshed = await session.get(IntegrationConnection, integration.id)
                assert refreshed.registry_version == "1.0"
                assert refreshed.mcp_tools == cached_tools
        finally:
            await engine.dispose()

    asyncio.run(scenario())

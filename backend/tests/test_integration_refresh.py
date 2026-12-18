import asyncio
import json
import base64
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, AgentIntegrationAccess, Base, IntegrationConnection
from app.schemas import MCPRegistryConnect


async def _async_value(value):
    return value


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



def test_durable_scheduler_refreshes_only_due_healthy_registry_mcp_connections(monkeypatch):
    async def scenario():
        engine, sessions = _integration_database()
        now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
        stale_at = now - timedelta(
            seconds=main._MCP_REGISTRY_HEALTH_INTERVAL_SECONDS + 60
        )
        recent_at = now - timedelta(minutes=5)

        def make_connection(
            connection_id,
            *,
            connector_type="mcp",
            registry_name="example/projects",
            status="connected",
            enabled=True,
            last_health_check_at=None,
        ):
            return IntegrationConnection(
                id=connection_id,
                name=connection_id,
                base_url="https://mcp.example.com/server",
                connector_type=connector_type,
                remote_url="https://mcp.example.com/server",
                registry_name=registry_name,
                registry_version="1.0",
                connection_status=status,
                enabled=enabled,
                last_health_check_at=last_health_check_at,
            )

        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            async with sessions() as session:
                session.add_all([
                    make_connection("unchecked"),
                    make_connection("stale", last_health_check_at=stale_at),
                    make_connection("recent", last_health_check_at=recent_at),
                    make_connection("needs-auth", status="needs_auth", last_health_check_at=stale_at),
                    make_connection("disabled", enabled=False, last_health_check_at=stale_at),
                    make_connection("not-registry", registry_name=None, last_health_check_at=stale_at),
                    make_connection(
                        "openapi",
                        connector_type="openapi",
                        registry_name=None,
                        last_health_check_at=stale_at,
                    ),
                ])
                await session.commit()

            refreshed_ids = []

            async def fake_refresh(integration_id, session):
                refreshed_ids.append(integration_id)
                item = await session.get(IntegrationConnection, integration_id)
                item.connection_status = "connected"
                item.last_health_error = None
                await session.commit()

            monkeypatch.setattr(main, "refresh_mcp_integration", fake_refresh)

            claimed = await main.refresh_due_mcp_integrations(
                session_factory=sessions,
                now=now,
            )

            assert set(claimed) == {"unchecked", "stale"}
            assert set(refreshed_ids) == set(claimed)

            async with sessions() as session:
                rows = {
                    item.id: item
                    for item in (await session.scalars(
                        select(IntegrationConnection)
                    )).all()
                }

                def as_utc(value):
                    return (
                        value.replace(tzinfo=timezone.utc)
                        if value.tzinfo is None
                        else value.astimezone(timezone.utc)
                    )

                assert as_utc(rows["unchecked"].last_health_check_at) == now
                assert as_utc(rows["stale"].last_health_check_at) == now
                assert as_utc(rows["recent"].last_health_check_at) == recent_at
                assert as_utc(rows["needs-auth"].last_health_check_at) == stale_at
                assert as_utc(rows["disabled"].last_health_check_at) == stale_at
                assert as_utc(rows["not-registry"].last_health_check_at) == stale_at
                assert as_utc(rows["openapi"].last_health_check_at) == stale_at
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_durable_scheduler_caps_registry_refresh_batch(monkeypatch):
    async def scenario():
        engine, sessions = _integration_database()
        now = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            async with sessions() as session:
                session.add_all([
                    IntegrationConnection(
                        id=f"due-{index}",
                        name=f"Due MCP {index}",
                        base_url=f"https://mcp-{index}.example.com/server",
                        connector_type="mcp",
                        registry_name=f"example/server-{index}",
                        connection_status="connected",
                        enabled=True,
                    )
                    for index in range(8)
                ])
                await session.commit()

            refreshed = []

            async def fake_refresh(integration_id, session):
                refreshed.append(integration_id)

            monkeypatch.setattr(main, "refresh_mcp_integration", fake_refresh)
            claimed = await main.refresh_due_mcp_integrations(
                session_factory=sessions,
                now=now,
            )
            assert len(claimed) == main._MCP_REGISTRY_HEALTH_BATCH_SIZE
            assert len(refreshed) == main._MCP_REGISTRY_HEALTH_BATCH_SIZE
        finally:
            await engine.dispose()

    asyncio.run(scenario())



def test_mcp_registry_onboarding_installs_live_tools_and_seeds_read_only_agent_access(monkeypatch):
    async def scenario():
        engine, sessions = _integration_database()
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            registry_record = _registry_server(version="3.1")
            registry_record["endpoint"] = "https://{tenant}.mcp.example.com/server"
            registry_record["headers"] = [
                {
                    "name": "X-API-Key",
                    "description": "Workspace API credential",
                    "isSecret": True,
                    "isRequired": True,
                },
                {
                    "name": "X-Workspace",
                    "description": "Workspace slug",
                    "isSecret": False,
                    "isRequired": True,
                },
            ]
            registry_record["variables"] = {
                "tenant": {
                    "description": "Workspace tenant",
                    "isRequired": True,
                    "isSecret": False,
                }
            }
            observed = {}

            # The production route must encrypt the credential bundle. The test
            # environment intentionally has no workspace encryption key, so use
            # a reversible test-only cipher while still asserting plaintext never
            # reaches the database or remote configuration JSON.
            monkeypatch.setattr(
                main,
                "encrypt_secret",
                lambda value: "test-encrypted::" + base64.b64encode(value.encode("utf-8")).decode("ascii"),
            )
            monkeypatch.setattr(
                main,
                "decrypt_secret",
                lambda value: base64.b64decode(value.removeprefix("test-encrypted::")).decode("utf-8"),
            )

            async def fake_get_server(name):
                assert name == "example/projects"
                return registry_record

            async def fake_initialize(endpoint, headers):
                observed["endpoint"] = endpoint
                observed["headers"] = dict(headers)
                return _mcp_tools(), {
                    "protocol_version": "2026-07-28",
                    "server_instructions": "Project tools.",
                }

            monkeypatch.setattr(main, "get_mcp_registry_server", fake_get_server)
            monkeypatch.setattr(main, "initialize_mcp_server", fake_initialize)

            async with sessions() as session:
                agents = [
                    Agent(id=f"mcp-agent-{i}", name=f"MCP Agent {i}", model="test/model", system_prompt="Use tools safely.")
                    for i in range(2)
                ]
                session.add_all(agents)
                await session.commit()

                connected = await main.connect_mcp_registry_server(
                    MCPRegistryConnect(
                        registry_name="example/projects",
                        headers={
                            "X-API-Key": "sensitive-test-credential",
                            "X-Workspace": "workspace-42",
                        },
                        variables={"tenant": "tenant-42"},
                    ),
                    session,
                )
                assert connected.connector_type == "mcp"
                assert connected.registry_name == "example/projects"
                assert connected.registry_version == "3.1"
                assert connected.connection_status == "connected"
                assert connected.operation_ids == ["list_projects", "delete_project"]
                assert observed["endpoint"] == "https://tenant-42.mcp.example.com/server"
                assert observed["headers"]["X-API-Key"] == "sensitive-test-credential"
                assert observed["headers"]["X-Workspace"] == "workspace-42"
                assert {item.name for item in connected.registry_headers} == {
                    "X-API-Key",
                    "X-Workspace",
                }
                assert connected.registry_headers[0].secret is True
                assert [item.name for item in connected.registry_variables] == ["tenant"]

                saved = await session.get(IntegrationConnection, connected.id)
                assert saved.credential_encrypted
                assert "sensitive-test-credential" not in saved.credential_encrypted
                assert "sensitive-test-credential" not in json.dumps(saved.remote_config)
                assert "workspace-42" not in json.dumps(saved.remote_config)
                assert "tenant-42" not in json.dumps(saved.remote_config)

                accesses = list((await session.scalars(
                    select(AgentIntegrationAccess).where(
                        AgentIntegrationAccess.integration_id == connected.id
                    )
                )).all())
                assert {item.agent_id for item in accesses} == {agent.id for agent in agents}
                assert all(item.allowed_operations == ["list_projects", "delete_project"] for item in accesses)
                assert all(item.allowed_write_operations == [] and not item.allow_write for item in accesses)
                assert all(item.permissions_initialized for item in accesses)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_mcp_registry_onboarding_rejects_incomplete_required_configuration(monkeypatch):
    async def scenario():
        engine, sessions = _integration_database()
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            registry_record = _registry_server()
            registry_record["headers"] = [{
                "name": "X-API-Key",
                "description": "Required secret",
                "isSecret": True,
                "isRequired": True,
            }]
            monkeypatch.setattr(main, "get_mcp_registry_server", lambda _name: _async_value(registry_record))
            async with sessions() as session:
                with pytest.raises(main.HTTPException) as missing:
                    await main.connect_mcp_registry_server(
                        MCPRegistryConnect(registry_name="example/projects"),
                        session,
                    )
                assert missing.value.status_code == 422
                assert "credential named 'X-API-Key'" in missing.value.detail
                assert await session.scalar(select(IntegrationConnection)) is None
        finally:
            await engine.dispose()

    asyncio.run(scenario())



def test_mcp_registry_search_exposes_configuration_requirements_without_secrets(monkeypatch):
    async def fake_search(query, limit):
        assert query == "email"
        assert limit == 8
        return [{
            "name": "example/email",
            "title": "Example Email",
            "description": "Send and receive email.",
            "version": "1.4.0",
            "repository_url": "https://github.com/example/email",
            "website_url": "https://example.com",
            "headers": [
                {
                    "name": "X-API-Key",
                    "description": "Secret API credential",
                    "isSecret": True,
                    "isRequired": True,
                    "default": "must-never-be-returned",
                },
                {
                    "name": "X-Workspace",
                    "description": "Workspace slug",
                    "isSecret": False,
                    "isRequired": True,
                    "default": None,
                },
            ],
            "variables": {
                "tenant": {
                    "description": "Workspace tenant",
                    "isRequired": True,
                    "isSecret": False,
                }
            },
        }]

    monkeypatch.setattr(main, "search_mcp_registry", fake_search)
    results = asyncio.run(main.search_mcp_registry_servers("email", 8))

    assert len(results) == 1
    assert {item.name for item in results[0].headers} == {"X-API-Key", "X-Workspace"}
    assert results[0].variables[0].name == "tenant"
    assert results[0].headers[0].has_default is False
    assert "must-never-be-returned" not in results[0].model_dump_json()

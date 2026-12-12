import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import (
    Agent,
    AgentIntegrationAccess,
    AgentIntegrationAccessRequest,
    Base,
    IntegrationConnection,
    Provider,
    WorkspaceOAuthAccount,
)
from app.schemas import AgentIntegrationAccessApprove


def _agent():
    return Agent(
        id="inventory-agent",
        name="Inventory agent",
        role="Research and operations",
        query="Use the connected services when authorized.",
        model="stub/test-model",
        system_prompt="Respect owner-controlled service permissions.",
        web_research_enabled=False,
        max_research_searches=1,
        research_instructions="",
    )


def _openapi_spec():
    return {
        "openapi": "3.0.3",
        "info": {"title": "Example service", "version": "1.0.0"},
        "paths": {
            "/items": {
                "get": {
                    "operationId": "listItems",
                    "summary": "List items",
                    "responses": {"200": {"description": "OK"}},
                },
                "post": {
                    "operationId": "createItem",
                    "summary": "Create item",
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {"schema": {"type": "object"}}},
                    },
                    "responses": {"201": {"description": "Created"}},
                },
            }
        },
    }


def test_shared_inventory_deduplicates_user_and_agent_service_rows_and_counts_tools():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _agent()
        user_connection = IntegrationConnection(
            id="user-api",
            name="Owner API",
            base_url="https://api.example.com/v1/",
            connector_type="openapi",
            openapi_spec=_openapi_spec(),
            auth_type="none",
            enabled=True,
            connection_status="connected",
            connection_source="user",
        )
        agent_connection = IntegrationConnection(
            id="agent-api",
            name="Discovered API",
            base_url="https://api.example.com/v1",
            connector_type="openapi",
            openapi_spec=_openapi_spec(),
            auth_type="none",
            enabled=True,
            connection_status="connected",
            connection_source="agent",
            created_by_agent_id=agent.id,
            registry_name="apis.guru:example:service",
        )
        grant = AgentIntegrationAccess(
            id="agent-api-grant",
            agent_id=agent.id,
            integration_id=agent_connection.id,
            allowed_operations=["listItems"],
            allow_write=False,
            require_approval=True,
            enabled=True,
        )
        request = AgentIntegrationAccessRequest(
            id="owner-api-request",
            agent_id=agent.id,
            integration_id=user_connection.id,
            requested_operations=["createItem"],
            requested_write=True,
            rationale="The task requires creating a new item.",
            status="pending",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        discovered_mcp = IntegrationConnection(
            id="agent-mcp",
            name="Agent calendar",
            base_url="https://mcp.example.com/calendar",
            remote_url="https://mcp.example.com/calendar",
            registry_name="calendar-server",
            connector_type="mcp",
            mcp_tools=[
                {"name": "search_events", "description": "Search calendar events"},
                {"name": "create_event", "description": "Create a calendar event"},
            ],
            auth_type="none",
            enabled=True,
            connection_status="connected",
            connection_source="agent",
            created_by_agent_id=agent.id,
        )
        user_mcp_connection = IntegrationConnection(
            id="user-mcp",
            name="Owner calendar",
            base_url="https://mcp.example.com/calendar",
            remote_url="https://mcp.example.com/calendar",
            connector_type="mcp",
            mcp_tools=[
                {"name": "search_events", "description": "Search calendar events"},
                {"name": "list_calendars", "description": "List calendars"},
            ],
            auth_type="none",
            enabled=True,
            connection_status="connected",
            connection_source="user",
        )
        discovered_mcp_grant = AgentIntegrationAccess(
            id="agent-mcp-grant",
            agent_id=agent.id,
            integration_id=discovered_mcp.id,
            allowed_operations=["search_events"],
            allow_write=False,
            require_approval=True,
            enabled=True,
        )
        github = Provider(
            id="inventory-github-provider",
            provider_type="github",
            name="GitHub",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-token",
            enabled=True,
        )
        google = WorkspaceOAuthAccount(
            id="google",
            provider="google",
            account_subject="google-owner",
            account_email="owner@example.com",
            granted_scopes=[
                "https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/drive.readonly",
            ],
            credential_encrypted="encrypted-google-token",
        )

        async with sessions() as session:
            session.add_all([
                agent, user_connection, agent_connection, grant, request,
                discovered_mcp, user_mcp_connection, discovered_mcp_grant, github, google,
            ])
            await session.commit()
            inventory = await main.list_integrations(session)

            assert len(inventory) == 4
            api = next(item for item in inventory if item.connector_type == "openapi")
            github_row = next(item for item in inventory if item.oauth_provider == "github")
            google_row = next(item for item in inventory if item.oauth_provider == "google")
            mcp_row = next(item for item in inventory if item.connector_type == "mcp")

            assert mcp_row.id == "user-mcp"
            assert mcp_row.connection_source == "user"
            assert mcp_row.connection_sources == ["agent", "user"]
            assert set(mcp_row.source_integration_ids) == {"agent-mcp", "user-mcp"}
            assert mcp_row.created_by_agent_id == agent.id
            assert mcp_row.tool_count == 3
            assert set(mcp_row.operation_ids) == {"search_events", "create_event", "list_calendars"}
            assert {item["integration_id"] for item in mcp_row.accesses} == {"agent-mcp"}
            assert {item["integration_id"] for item in mcp_row.source_operations} == {"agent-mcp", "user-mcp"}
            assert api.id == "user-api"
            assert api.connection_source == "user"
            assert api.connection_sources == ["agent", "user"]
            assert set(api.source_integration_ids) == {"agent-api", "user-api"}
            assert {item["integration_id"] for item in api.source_operations} == {"agent-api", "user-api"}
            assert api.user_has_access is True
            assert api.operation_ids == ["listItems", "createItem"]
            assert api.tool_count == 2
            assert len(api.accesses) == 1
            assert api.accesses[0]["integration_id"] == "agent-api"
            assert len(api.access_requests) == 1
            assert api.access_requests[0]["integration_id"] == "user-api"
            assert api.access_requests[0]["status"] == "pending"
            assert github_row.tool_count == 2
            assert "publish_workspace_product_to_github" in github_row.operation_ids
            assert google_row.tool_count == 1
            assert len(google_row.operation_ids) == 4

        await engine.dispose()

    asyncio.run(scenario())


def test_owner_can_grant_an_agent_only_the_requested_service_operations():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _agent()
        integration = IntegrationConnection(
            id="grantable-api",
            name="Grantable API",
            base_url="https://api.example.com",
            connector_type="openapi",
            openapi_spec=_openapi_spec(),
            auth_type="none",
            enabled=True,
            connection_status="connected",
            connection_source="user",
        )
        request = AgentIntegrationAccessRequest(
            id="grant-request",
            agent_id=agent.id,
            integration_id=integration.id,
            requested_operations=["listItems"],
            requested_write=False,
            rationale="Read item records for the user's report.",
            status="pending",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        async with sessions() as session:
            session.add_all([agent, integration, request])
            await session.commit()

            granted = await main.approve_integration_access_request(
                integration.id,
                request.id,
                AgentIntegrationAccessApprove(
                    allowed_operations=["listItems"],
                    allow_write=False,
                    require_approval=True,
                ),
                session,
            )
            saved = await session.scalar(
                select(AgentIntegrationAccess).where(
                    AgentIntegrationAccess.integration_id == integration.id,
                    AgentIntegrationAccess.agent_id == agent.id,
                )
            )
            saved_request = await session.get(AgentIntegrationAccessRequest, request.id)
            assert granted.integration_id == integration.id
            assert saved is not None
            assert saved.enabled is True
            assert saved.allowed_operations == ["listItems"]
            assert saved.allow_write is False
            assert saved.require_approval is True
            assert saved_request.status == "granted"

        await engine.dispose()

    asyncio.run(scenario())


def test_owner_cannot_grant_operations_outside_the_agent_requested_scope():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _agent()
        integration = IntegrationConnection(
            id="scoped-api",
            name="Scoped API",
            base_url="https://api.example.com",
            connector_type="openapi",
            openapi_spec=_openapi_spec(),
            auth_type="none",
            enabled=True,
            connection_status="connected",
            connection_source="user",
        )
        request = AgentIntegrationAccessRequest(
            id="scoped-request",
            agent_id=agent.id,
            integration_id=integration.id,
            requested_operations=["listItems"],
            requested_write=False,
            rationale="Read item records.",
            status="pending",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        async with sessions() as session:
            session.add_all([agent, integration, request])
            await session.commit()
            try:
                await main.approve_integration_access_request(
                    integration.id,
                    request.id,
                    AgentIntegrationAccessApprove(
                        allowed_operations=["createItem"],
                        allow_write=True,
                        require_approval=True,
                    ),
                    session,
                )
            except Exception as exc:
                assert getattr(exc, "status_code", None) == 422
            else:
                raise AssertionError("The owner must not silently expand the agent's requested scope.")

            assert await session.scalar(
                select(AgentIntegrationAccess).where(
                    AgentIntegrationAccess.integration_id == integration.id
                )
            ) is None

        await engine.dispose()

    asyncio.run(scenario())


def test_owner_can_deny_a_pending_service_access_request():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = _agent()
        integration = IntegrationConnection(
            id="deny-api",
            name="Deny API",
            base_url="https://api.example.com",
            connector_type="openapi",
            openapi_spec=_openapi_spec(),
            auth_type="none",
            enabled=True,
            connection_status="connected",
            connection_source="user",
        )
        request = AgentIntegrationAccessRequest(
            id="deny-request",
            agent_id=agent.id,
            integration_id=integration.id,
            requested_operations=["listItems"],
            requested_write=False,
            rationale="Read records.",
            status="pending",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        async with sessions() as session:
            session.add_all([agent, integration, request])
            await session.commit()
            denied = await main.deny_integration_access_request(
                integration.id,
                request.id,
                session,
            )
            assert denied.status == "denied"
            assert await session.scalar(
                select(AgentIntegrationAccess).where(
                    AgentIntegrationAccess.integration_id == integration.id
                )
            ) is None

        await engine.dispose()

    asyncio.run(scenario())

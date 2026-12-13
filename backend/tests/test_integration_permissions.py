import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from types import SimpleNamespace

from app.integration_permissions import (
    ensure_workspace_agent_accesses,
    integration_operation_ids,
    integration_write_operation_ids,
)
from app.models import Agent, AgentIntegrationAccess, Base, IntegrationConnection


def test_mcp_operation_inventory_marks_unannotated_mutations_as_sensitive():
    integration = SimpleNamespace(
        connector_type="mcp",
        mcp_tools=[
            {"name": "list_projects", "annotations": {"readOnlyHint": True}},
            {"name": "create_project", "annotations": {}},
        ],
    )

    assert integration_operation_ids(integration) == ["list_projects", "create_project"]
    assert integration_write_operation_ids(integration) == ["create_project"]


OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "Shared plugin", "version": "1.0.0"},
    "paths": {
        "/messages": {
            "get": {"operationId": "listMessages", "summary": "List messages"},
            "post": {"operationId": "sendMessage", "summary": "Send message"},
        }
    },
}


def test_shared_integration_is_provisioned_for_all_agents_with_safe_defaults():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                agents = [
                    Agent(id="agent-a", name="Agent A", model="test-model", system_prompt=""),
                    Agent(id="agent-b", name="Agent B", model="test-model", system_prompt=""),
                ]
                integration = IntegrationConnection(
                    id="plugin-one",
                    name="Shared plugin",
                    base_url="https://api.example.com",
                    connector_type="openapi",
                    openapi_spec=OPENAPI,
                    auth_type="none",
                    credential_header="Authorization",
                    credential_prefix="Bearer ",
                    allow_private_network=False,
                    enabled=True,
                )
                session.add_all([*agents, integration])
                await session.flush()

                accesses = await ensure_workspace_agent_accesses(session, integration)
                assert {access.agent_id for access in accesses} == {"agent-a", "agent-b"}
                for access in accesses:
                    assert access.enabled is True
                    assert access.allowed_operations == ["listMessages", "sendMessage"]
                    assert access.allowed_write_operations == []
                    assert access.allow_write is False
                    assert access.require_approval is True
                session.add(Agent(
                    id="agent-c",
                    name="Agent C",
                    model="test-model",
                    system_prompt="",
                ))
                await session.flush()
                refreshed = await ensure_workspace_agent_accesses(session, integration)
                added = next(access for access in refreshed if access.agent_id == "agent-c")
                assert added.allowed_operations == ["listMessages", "sendMessage"]
                assert added.allowed_write_operations == []
                assert added.allow_write is False
                await session.commit()
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_shared_access_reconciliation_preserves_per_agent_choices_and_prunes_removed_tools():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                agent = Agent(id="agent-a", name="Agent A", model="test-model", system_prompt="")
                integration = IntegrationConnection(
                    id="plugin-one",
                    name="Shared plugin",
                    base_url="https://api.example.com",
                    connector_type="openapi",
                    openapi_spec=OPENAPI,
                    auth_type="none",
                    credential_header="Authorization",
                    credential_prefix="Bearer ",
                    allow_private_network=False,
                    enabled=True,
                )
                access = AgentIntegrationAccess(
                    id="access-a",
                    agent_id="agent-a",
                    integration_id="plugin-one",
                    allowed_operations=["listMessages", "sendMessage"],
                    allowed_write_operations=["sendMessage"],
                    allow_write=False,
                    require_approval=False,
                    enabled=False,
                )
                session.add_all([agent, integration, access])
                await session.flush()

                integration.openapi_spec = {
                    **OPENAPI,
                    "paths": {"/messages": {"get": OPENAPI["paths"]["/messages"]["get"]}},
                }
                accesses = await ensure_workspace_agent_accesses(session, integration)
                saved = next(item for item in accesses if item.agent_id == "agent-a")

                assert saved.allowed_operations == ["listMessages"]
                assert saved.allowed_write_operations == []
                assert saved.require_approval is False
                assert saved.enabled is False
        finally:
            await engine.dispose()

    asyncio.run(run())

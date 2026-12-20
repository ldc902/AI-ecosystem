import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, AgentIntegrationAccess, Base, IntegrationConnection


OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "Messaging service", "version": "1.0.0"},
    "paths": {
        "/messages": {
            "get": {"operationId": "listMessages", "summary": "List messages"},
            "post": {"operationId": "sendMessage", "summary": "Send message"},
        }
    },
}


def test_tool_catalog_searches_shared_inventory_and_reports_agent_grants():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            async with sessions() as session:
                session.add_all([
                    Agent(id="agent-a", name="Agent A", model="test-model", system_prompt=""),
                    Agent(id="agent-b", name="Agent B", model="test-model", system_prompt=""),
                    Agent(id="agent-c", name="Agent C", model="test-model", system_prompt=""),
                    IntegrationConnection(
                        id="messages-service",
                        name="Messaging service",
                        base_url="https://api.example.com",
                        connector_type="openapi",
                        openapi_spec=OPENAPI,
                        auth_type="none",
                        credential_header="Authorization",
                        credential_prefix="Bearer ",
                        allow_private_network=False,
                        enabled=True,
                    ),
                ])
                await session.flush()
                session.add_all([
                    AgentIntegrationAccess(
                        id="access-a",
                        integration_id="messages-service",
                        agent_id="agent-a",
                        allowed_operations=["listMessages", "sendMessage"],
                        allowed_write_operations=[],
                        allow_write=False,
                        permissions_initialized=True,
                    ),
                    AgentIntegrationAccess(
                        id="access-b",
                        integration_id="messages-service",
                        agent_id="agent-b",
                        allowed_operations=["listMessages"],
                        allowed_write_operations=[],
                        allow_write=False,
                        permissions_initialized=True,
                    ),
                    AgentIntegrationAccess(
                        id="access-c",
                        integration_id="messages-service",
                        agent_id="agent-c",
                        allowed_operations=["listMessages", "sendMessage"],
                        allowed_write_operations=["sendMessage"],
                        allow_write=False,
                        permissions_initialized=True,
                    ),
                ])
                await session.commit()

                entries = await main.list_tool_catalog(
                    q=None, agent_id=None, limit=100, session=session
                )
                read_entry = next(item for item in entries if item.operation_id == "listMessages")
                write_entry = next(item for item in entries if item.operation_id == "sendMessage")
                read_grants = {item.agent_id: item for item in read_entry.agent_grants}
                write_grants = {item.agent_id: item for item in write_entry.agent_grants}

                assert read_grants["agent-a"].operation_granted is True
                assert read_grants["agent-a"].write_authorized is False
                assert read_grants["agent-a"].requires_owner_approval is False
                assert write_grants["agent-a"].operation_granted is True
                assert write_grants["agent-a"].write_authorized is False
                assert write_grants["agent-a"].requires_owner_approval is True
                assert write_grants["agent-b"].operation_granted is False
                assert write_grants["agent-b"].requires_owner_approval is False
                assert write_grants["agent-c"].operation_granted is True
                assert write_grants["agent-c"].write_authorized is True
                assert write_grants["agent-c"].requires_owner_approval is False

                filtered = await main.list_tool_catalog(
                    q="send message",
                    agent_id="agent-b",
                    limit=100,
                    session=session,
                )
                assert [item.operation_id for item in filtered] == ["sendMessage"]
                assert filtered[0].agent_grants[0].agent_id == "agent-b"
                assert filtered[0].agent_grants[0].operation_granted is False

                bounded = await main.list_tool_catalog(
                    q=None, agent_id=None, limit=1, session=session
                )
                assert len(bounded) == 1

                with pytest.raises(HTTPException) as missing:
                    await main.list_tool_catalog(
                        q=None, agent_id="missing-agent", limit=100, session=session
                    )
                assert missing.value.status_code == 404
                with pytest.raises(HTTPException) as long_query:
                    await main.list_tool_catalog(
                        q="x" * 201, agent_id=None, limit=100, session=session
                    )
                assert long_query.value.status_code == 422
        finally:
            await engine.dispose()

    asyncio.run(scenario())

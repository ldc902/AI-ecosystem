import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from types import SimpleNamespace

from app.integration_permissions import (
    ensure_google_workspace_integration,
    ensure_workspace_agent_accesses,
    integration_operation_details,
    integration_operation_ids,
    integration_write_operation_ids,
    is_google_workspace_oauth_integration,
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
                    assert access.allowed_operations == ["listMessages", "sendMessage"]
                    assert access.allowed_write_operations == []
                    assert access.allow_write is False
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
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_openapi_operation_inventory_includes_read_write_update_and_delete_permissions():
    integration = SimpleNamespace(
        connector_type="openapi",
        openapi_spec={
            "openapi": "3.0.3",
            "info": {"title": "Service", "version": "1.0.0"},
            "paths": {
                "/items": {
                    "get": {"operationId": "listItems", "summary": "List items"},
                    "post": {"operationId": "createItem", "summary": "Create item"},
                    "patch": {"operationId": "updateItem", "summary": "Update item"},
                    "delete": {"operationId": "deleteItem", "summary": "Delete item"},
                }
            },
        },
    )

    operations = integration_operation_details(integration)
    assert [(item["operation_id"], item["permission"]) for item in operations] == [
        ("listItems", "read"),
        ("createItem", "write"),
        ("updateItem", "update"),
        ("deleteItem", "delete"),
    ]
    assert all(item["method"] and item["path"] and item["summary"] for item in operations)


def test_mcp_operation_inventory_exposes_read_and_mutating_tool_permissions():
    integration = SimpleNamespace(
        connector_type="mcp",
        mcp_tools=[
            {"name": "list_projects", "description": "List projects", "annotations": {"readOnlyHint": True}},
            {"name": "create_project", "description": "Create a project"},
            {"name": "update_project", "description": "Update a project"},
            {"name": "delete_project", "description": "Delete a project"},
        ],
    )

    operations = integration_operation_details(integration)
    assert [(item["operation_id"], item["permission"]) for item in operations] == [
        ("list_projects", "read"),
        ("create_project", "write"),
        ("update_project", "update"),
        ("delete_project", "delete"),
    ]
    assert all(item["method"] == "MCP" for item in operations)


def test_github_oauth_inventory_lists_only_native_supported_actions():
    integration = SimpleNamespace(
        connector_type="oauth",
        name="GitHub account",
        base_url="https://api.github.com",
        remote_url=None,
        registry_name=None,
        openapi_spec=None,
        mcp_tools=None,
    )

    operations = integration_operation_details(integration)
    operation_permissions = {
        item["operation_id"]: item["permission"] for item in operations
    }

    assert operation_permissions["list_repositories"] == "read"
    assert operation_permissions["inspect_pull_request"] == "read"
    assert operation_permissions["pull"] == "update"
    assert operation_permissions["create_branch"] == "write"
    assert operation_permissions["publish_workspace_product_to_github"] == "write"
    assert "delete" not in operation_permissions.values()
    assert integration_operation_ids(integration) == list(operation_permissions)
    assert set(integration_write_operation_ids(integration)) == {
        operation_id
        for operation_id, permission in operation_permissions.items()
        if permission != "read"
    }


def test_github_oauth_existing_empty_access_is_initialized_once_with_safe_defaults():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                agent = Agent(id="github-agent", name="GitHub Agent", model="test-model", system_prompt="")
                integration = IntegrationConnection(
                    id="github-oauth",
                    name="GitHub",
                    base_url="https://api.github.com",
                    connector_type="oauth",
                    openapi_spec=None,
                    auth_type="none",
                    credential_header="Authorization",
                    credential_prefix="Bearer ",
                    allow_private_network=False,
                    enabled=True,
                )
                access = AgentIntegrationAccess(
                    id="github-access",
                    agent_id=agent.id,
                    integration_id=integration.id,
                    allowed_operations=[],
                    allowed_write_operations=[],
                    allow_write=False,
                    permissions_initialized=False,
                )
                session.add_all([agent, integration, access])
                await session.flush()

                initialized = await ensure_workspace_agent_accesses(session, integration)
                saved = next(item for item in initialized if item.agent_id == agent.id)
                operation_permissions = {
                    item["operation_id"]: item["permission"]
                    for item in integration_operation_details(integration)
                }
                assert saved.permissions_initialized is True
                assert saved.allowed_operations == list(operation_permissions)
                assert saved.allowed_write_operations == []
                assert saved.allow_write is False

                saved.allowed_operations = []
                saved.permissions_initialized = True
                refreshed = await ensure_workspace_agent_accesses(session, integration)
                preserved = next(item for item in refreshed if item.agent_id == agent.id)
                assert preserved.allowed_operations == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_google_workspace_oauth_inventory_exposes_supported_read_only_actions():
    integration = SimpleNamespace(
        connector_type="oauth",
        name="Google Workspace",
        base_url="https://www.googleapis.com",
        remote_url=None,
        registry_name=None,
        openapi_spec=None,
        mcp_tools=None,
    )

    operations = integration_operation_details(integration)
    assert [item["operation_id"] for item in operations] == [
        "search_gmail",
        "read_gmail_message",
        "search_drive",
        "read_drive_file",
    ]
    assert all(item["permission"] == "read" for item in operations)
    assert all(item["method"] == "GET" and item["path"] for item in operations)
    assert integration_operation_ids(integration) == [
        "search_gmail",
        "read_gmail_message",
        "search_drive",
        "read_drive_file",
    ]
    assert integration_write_operation_ids(integration) == []
    assert is_google_workspace_oauth_integration(integration)


def test_legacy_google_workspace_oauth_placeholder_uses_native_inventory_but_real_openapi_does_not():
    legacy_placeholder = SimpleNamespace(
        connector_type="openapi",
        name="Google Workspace",
        base_url="https://www.googleapis.com",
        remote_url=None,
        registry_name=None,
        openapi_spec=None,
    )
    configured_openapi = SimpleNamespace(
        connector_type="openapi",
        name="Google Workspace",
        base_url="https://api.example.com",
        remote_url=None,
        registry_name=None,
        openapi_spec=OPENAPI,
    )

    assert is_google_workspace_oauth_integration(legacy_placeholder)
    assert len(integration_operation_details(legacy_placeholder)) == 4
    assert not is_google_workspace_oauth_integration(configured_openapi)
    assert integration_operation_ids(configured_openapi) == ["listMessages", "sendMessage"]


def test_google_workspace_oauth_access_is_provisioned_with_read_only_defaults():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                agent = Agent(
                    id="google-agent",
                    name="Google Agent",
                    model="test-model",
                    system_prompt="",
                )
                integration = IntegrationConnection(
                    id="google-workspace-oauth",
                    name="Google Workspace",
                    base_url="https://www.googleapis.com",
                    connector_type="oauth",
                    openapi_spec=None,
                    auth_type="none",
                    credential_header="Authorization",
                    credential_prefix="Bearer ",
                    allow_private_network=False,
                    enabled=True,
                )
                session.add_all([agent, integration])
                await session.flush()

                accesses = await ensure_workspace_agent_accesses(session, integration)
                saved = next(item for item in accesses if item.agent_id == agent.id)

                assert saved.allowed_operations == [
                    "search_gmail",
                    "read_gmail_message",
                    "search_drive",
                    "read_drive_file",
                ]
                assert saved.allowed_write_operations == []
                assert saved.allow_write is False
                assert saved.permissions_initialized is True
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_provider_backed_builtin_services_expose_their_supported_actions():
    services = {
        "resend-email-sender": [("send_workspace_email", "write")],
        "fal-video-generator": [("generate_workspace_video", "write")],
        "openai-image-generator": [
            ("generate_workspace_image", "write"),
            ("generate_workspace_animation", "write"),
        ],
    }

    for integration_id, expected in services.items():
        integration = SimpleNamespace(
            id=integration_id,
            name=integration_id,
            connector_type="builtin",
            openapi_spec=None,
            mcp_tools=None,
        )
        operations = integration_operation_details(integration)
        assert [
            (item["operation_id"], item["permission"]) for item in operations
        ] == expected
        assert integration_operation_ids(integration) == [
            operation_id for operation_id, _permission in expected
        ]
        assert set(integration_write_operation_ids(integration)) == {
            operation_id for operation_id, _permission in expected
        }


def test_provider_backed_builtin_services_get_safe_per_agent_defaults():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                agent = Agent(
                    id="native-agent",
                    name="Native Agent",
                    model="test-model",
                    system_prompt="",
                )
                services = [
                    IntegrationConnection(
                        id=integration_id,
                        name=integration_id,
                        base_url="https://api.example.com",
                        connector_type="builtin",
                        openapi_spec=None,
                        auth_type="none",
                        credential_header="Authorization",
                        credential_prefix="Bearer ",
                        allow_private_network=False,
                        enabled=True,
                    )
                    for integration_id in (
                        "resend-email-sender",
                        "fal-video-generator",
                        "openai-image-generator",
                    )
                ]
                session.add_all([agent, *services])
                await session.flush()

                for integration in services:
                    accesses = await ensure_workspace_agent_accesses(session, integration)
                    saved = next(item for item in accesses if item.agent_id == agent.id)
                    assert saved.allowed_operations == integration_operation_ids(integration)
                    assert saved.allowed_write_operations == []
                    assert saved.allow_write is False
                    assert saved.permissions_initialized is True
        finally:
            await engine.dispose()

    asyncio.run(run())



def test_split_google_oauth_rows_are_consolidated_without_broadening_agent_grants():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                drive_agent = Agent(
                    id="drive-agent",
                    name="Drive Agent",
                    model="test-model",
                    system_prompt="",
                )
                gmail_agent = Agent(
                    id="gmail-agent",
                    name="Gmail Agent",
                    model="test-model",
                    system_prompt="",
                )
                drive = IntegrationConnection(
                    id="google-drive-oauth",
                    name="Drive",
                    base_url="https://www.googleapis.com/drive/v3",
                    connector_type="oauth",
                    openapi_spec=None,
                    auth_type="none",
                    credential_header="Authorization",
                    credential_prefix="Bearer ",
                    allow_private_network=False,
                    enabled=False,
                    connection_status="disconnected",
                )
                gmail = IntegrationConnection(
                    id="google-gmail-oauth",
                    name="Gmail",
                    base_url="https://gmail.googleapis.com/gmail/v1",
                    connector_type="oauth",
                    openapi_spec=None,
                    auth_type="none",
                    credential_header="Authorization",
                    credential_prefix="Bearer ",
                    allow_private_network=False,
                    enabled=False,
                    connection_status="disconnected",
                )
                session.add_all([
                    drive_agent,
                    gmail_agent,
                    drive,
                    gmail,
                    AgentIntegrationAccess(
                        id="drive-agent-drive-access",
                        agent_id=drive_agent.id,
                        integration_id=drive.id,
                        allowed_operations=["*"],
                        allowed_write_operations=[],
                        allow_write=False,
                        permissions_initialized=True,
                    ),
                    AgentIntegrationAccess(
                        id="drive-agent-gmail-access",
                        agent_id=drive_agent.id,
                        integration_id=gmail.id,
                        allowed_operations=[],
                        allowed_write_operations=[],
                        allow_write=False,
                        permissions_initialized=True,
                    ),
                    AgentIntegrationAccess(
                        id="gmail-agent-drive-access",
                        agent_id=gmail_agent.id,
                        integration_id=drive.id,
                        allowed_operations=[],
                        allowed_write_operations=[],
                        allow_write=False,
                        permissions_initialized=True,
                    ),
                    AgentIntegrationAccess(
                        id="gmail-agent-gmail-access",
                        agent_id=gmail_agent.id,
                        integration_id=gmail.id,
                        allowed_operations=["search_gmail"],
                        allowed_write_operations=[],
                        allow_write=False,
                        permissions_initialized=True,
                    ),
                ])
                await session.flush()

                unified = await ensure_google_workspace_integration(
                    session,
                    create_if_missing=False,
                )
                assert unified is not None
                assert unified.id == "google-workspace-oauth"
                assert unified.name == "Google Workspace"
                assert unified.enabled is False
                assert unified.connection_status == "disconnected"
                assert await session.get(IntegrationConnection, "google-drive-oauth") is None
                assert await session.get(IntegrationConnection, "google-gmail-oauth") is None

                integrations = list(
                    (await session.scalars(select(IntegrationConnection))).all()
                )
                assert [item.id for item in integrations] == ["google-workspace-oauth"]

                accesses = list(
                    (
                        await session.scalars(
                            select(AgentIntegrationAccess).where(
                                AgentIntegrationAccess.integration_id == unified.id
                            )
                        )
                    ).all()
                )
                by_agent = {item.agent_id: item for item in accesses}
                assert by_agent[drive_agent.id].allowed_operations == [
                    "search_drive",
                    "read_drive_file",
                ]
                assert by_agent[gmail_agent.id].allowed_operations == ["search_gmail"]
                assert all(item.allowed_write_operations == [] for item in accesses)
                assert all(item.allow_write is False for item in accesses)
                assert all(item.permissions_initialized is True for item in accesses)

                # The consolidation is idempotent: subsequent reads do not recreate split rows.
                again = await ensure_google_workspace_integration(
                    session,
                    create_if_missing=False,
                )
                assert again is unified
                integrations_again = list(
                    (await session.scalars(select(IntegrationConnection))).all()
                )
                assert [item.id for item in integrations_again] == [
                    "google-workspace-oauth"
                ]
        finally:
            await engine.dispose()

    asyncio.run(run())

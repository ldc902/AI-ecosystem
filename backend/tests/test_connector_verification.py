import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import Request

from app import connector_verification as verification
from app.models import (
    Agent,
    AgentIntegrationAccess,
    AgentToolAction,
    Base,
    IntegrationConnection,
    Provider,
    WorkspaceOAuthAccount,
)


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _agent():
    return Agent(
        id="verification-agent",
        name="Verification Agent",
        role="General-purpose agent",
        query="",
        user_question="",
        model="stub/test-model",
        system_prompt="Use only currently granted read operations.",
        enabled=True,
        web_research_enabled=False,
    )


def _request(token=None):
    headers = []
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/api/v1/integrations/test/verify",
        "headers": headers,
        "query_string": b"",
        "server": ("testserver", 80),
        "client": ("testclient", 123),
        "scheme": "http",
    })


def _access(integration_id, operations):
    return AgentIntegrationAccess(
        id=f"access-{integration_id}",
        agent_id="verification-agent",
        integration_id=integration_id,
        allowed_operations=operations,
        allowed_write_operations=[],
        allow_write=False,
        permissions_initialized=True,
    )


def test_owner_verification_requires_a_configured_matching_application_key(monkeypatch):
    monkeypatch.setattr(verification.settings, "app_api_key", None)
    with pytest.raises(HTTPException) as missing:
        verification._require_owner_key(_request("some-key"))
    assert missing.value.status_code == 403

    monkeypatch.setattr(verification.settings, "app_api_key", "owner-test-key")
    with pytest.raises(HTTPException) as wrong:
        verification._require_owner_key(_request("wrong-key"))
    assert wrong.value.status_code == 403

    verification._require_owner_key(_request("owner-test-key"))


def test_github_remote_verification_uses_existing_agent_read_grant_and_hides_identity(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        calls = []
        monkeypatch.setattr(verification, "decrypt_secret", lambda _: "saved-github-token")
        monkeypatch.setattr(verification, "supports_github_remote", lambda provider: provider.api_key == "saved-github-token")

        async def check(token):
            calls.append(token)
            return {"status": "connected", "login": "private-account-name"}

        monkeypatch.setattr(verification, "check_github_connection", check)
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="github",
                    name="GitHub",
                    base_url="https://api.github.com",
                    connector_type="oauth",
                    auth_type="none",
                    connection_status="connected",
                    enabled=True,
                ),
                _access("github", ["check_connection"]),
                Provider(
                    id="github-provider",
                    provider_type="github",
                    name="GitHub",
                    api_base="https://api.github.com",
                    api_key_encrypted="encrypted-github-token",
                    enabled=True,
                ),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="github",
                agent_id="verification-agent",
            )

            assert result["status"] == "verified"
            assert result["checked_operations"] == ["check_connection"]
            assert result["external_writes_executed"] is False
            assert result["response_data_returned"] is False
            assert "private-account-name" not in str(result)
            assert "saved-github-token" not in str(result)
            assert calls == ["saved-github-token"]
            action = await session.scalar(select(AgentToolAction))
            assert action.status == "executed"
            assert action.run_id is None
            assert action.arguments["owner_invoked"] is True
            assert action.result.find("private-account-name") == -1
            integration = await session.get(IntegrationConnection, "github")
            assert integration.last_health_check_at is not None
            assert integration.last_health_error is None

        await engine.dispose()

    asyncio.run(scenario())


def test_github_verification_does_not_contact_remote_without_the_agent_read_grant(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        def unexpected(_token):
            raise AssertionError("Remote verification must not bypass the agent's read grant.")

        monkeypatch.setattr(verification, "check_github_connection", unexpected)
        monkeypatch.setattr(verification, "decrypt_secret", lambda _: "saved-token")
        monkeypatch.setattr(verification, "supports_github_remote", lambda _provider: True)
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="github",
                    name="GitHub",
                    base_url="https://api.github.com",
                    connector_type="oauth",
                    auth_type="none",
                    enabled=True,
                ),
                _access("github", []),
                Provider(
                    id="github-provider",
                    provider_type="github",
                    name="GitHub",
                    api_base="https://api.github.com",
                    api_key_encrypted="encrypted",
                    enabled=True,
                ),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="github",
                agent_id="verification-agent",
            )

            assert result["status"] == "blocked"
            assert result["code"] == "agent_read_grant_missing"
            assert (await session.scalar(select(AgentToolAction))).status == "blocked"

        await engine.dispose()

    asyncio.run(scenario())


def _openapi_integration(*, method="get", required_parameter=False):
    operation = {
        "operationId": "health_check",
        "responses": {"200": {"description": "OK"}},
    }
    if required_parameter:
        operation["parameters"] = [{
            "name": "resource_id",
            "in": "query",
            "required": True,
            "schema": {"type": "string"},
        }]
    return IntegrationConnection(
        id="catalog-api",
        name="Catalog API",
        base_url="https://catalog.example.com",
        connector_type="openapi",
        openapi_spec={
            "openapi": "3.0.1",
            "info": {"title": "Catalog", "version": "1.0"},
            "paths": {"/health": {method: operation}},
        },
        auth_type="none",
        connection_status="connected",
        enabled=True,
    )


def test_openapi_verification_calls_only_selected_granted_get_and_discards_body(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        calls = []

        async def execute(integration, operation, arguments, credential):
            calls.append((operation["method"], operation["operation_id"], arguments, credential))
            return {
                "status_code": 200,
                "content_type": "application/json",
                "body": {"private_record": "must not be returned"},
            }

        monkeypatch.setattr(verification, "execute_openapi_operation", execute)
        async with sessions() as session:
            session.add_all([
                _agent(),
                _openapi_integration(),
                _access("catalog-api", ["health_check"]),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="catalog-api",
                agent_id="verification-agent",
                operation_id="health_check",
            )

            assert result["status"] == "verified"
            assert result["http_status"] == 200
            assert calls == [("GET", "health_check", {}, None)]
            assert "must not be returned" not in str(result)
            assert (await session.scalar(select(AgentToolAction))).status == "executed"

        await engine.dispose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("method", "required_parameter", "expected_code"),
    [
        ("post", False, "read_get_operation_required"),
        ("get", True, "operation_requires_input"),
    ],
)
def test_openapi_verification_rejects_non_get_or_input_dependent_operations(
    monkeypatch, method, required_parameter, expected_code
):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        def unexpected(*_args, **_kwargs):
            raise AssertionError("An ineligible operation must be rejected before network access.")

        monkeypatch.setattr(verification, "execute_openapi_operation", unexpected)
        async with sessions() as session:
            session.add_all([
                _agent(),
                _openapi_integration(method=method, required_parameter=required_parameter),
                _access("catalog-api", ["health_check"]),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="catalog-api",
                agent_id="verification-agent",
                operation_id="health_check",
            )

            assert result["status"] == "blocked"
            assert result["code"] == expected_code
            assert (await session.scalar(select(AgentToolAction))).status == "blocked"

        await engine.dispose()

    asyncio.run(scenario())


def test_mcp_verification_uses_discovery_and_tools_list_without_calling_any_tool(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        calls = []

        async def initialize(endpoint, headers):
            calls.append((endpoint, headers))
            return [
                {"name": "list_projects", "input_schema": {"type": "object", "properties": {}}},
                {"name": "delete_project", "input_schema": {"type": "object", "properties": {}}},
            ], {"protocol_version": "2026-07-28"}

        monkeypatch.setattr(verification, "initialize_mcp_server", initialize)
        monkeypatch.setattr(verification, "_mcp_headers", lambda _integration: {"Authorization": "Bearer test"})
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="project-mcp",
                    name="Project MCP",
                    base_url="https://mcp.example.com/mcp",
                    remote_url="https://mcp.example.com/mcp",
                    connector_type="mcp",
                    mcp_tools=[
                        {"name": "list_projects", "description": "List projects"},
                        {"name": "delete_project", "description": "Delete a project"},
                    ],
                    remote_config={},
                    enabled=True,
                    connection_status="connected",
                ),
                _access("project-mcp", ["list_projects", "delete_project"]),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="project-mcp",
                agent_id="verification-agent",
            )

            assert result["status"] == "verified"
            assert result["tool_calls_executed"] == 0
            assert result["matching_read_tool_count"] == 1
            assert calls == [("https://mcp.example.com/mcp", {"Authorization": "Bearer test"})]
            assert (await session.scalar(select(AgentToolAction))).http_method == "MCP"

        await engine.dispose()

    asyncio.run(scenario())


def test_google_verification_checks_scopes_and_agent_grants_before_remote_access(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async def unexpected(*_args, **_kwargs):
            raise AssertionError("Google APIs must not be called when required scopes are missing.")

        monkeypatch.setattr(verification, "verify_google_workspace_connection", unexpected)
        monkeypatch.setattr(
            verification,
            "decrypt_secret",
            lambda _value: json.dumps({"refresh_token": "refresh-token"}),
        )
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="google-workspace-oauth",
                    name="Google Workspace",
                    base_url="https://www.googleapis.com",
                    connector_type="oauth",
                    auth_type="none",
                    enabled=True,
                    connection_status="connected",
                ),
                _access("google-workspace-oauth", ["search_gmail", "search_drive"]),
                WorkspaceOAuthAccount(
                    id="google",
                    provider="google",
                    account_subject="subject",
                    account_email="owner@example.com",
                    granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"],
                    credential_encrypted="encrypted-google-token",
                    token_expires_at=datetime.now(timezone.utc),
                ),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="google-workspace-oauth",
                agent_id="verification-agent",
            )

            assert result["status"] == "blocked"
            assert result["code"] == "oauth_scopes_insufficient"
            assert result["missing_scopes"] == [
                "https://www.googleapis.com/auth/drive.readonly"
            ]

        await engine.dispose()

    asyncio.run(scenario())


def test_google_verification_invokes_only_two_limited_reads_and_records_no_account_data(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        calls = []

        async def verify_google(
            session, account, *, verify_gmail=True, verify_drive=True
        ):
            calls.append((account.provider, verify_gmail, verify_drive))
            checks = {}
            if verify_gmail:
                checks["gmail_read"] = 200
            if verify_drive:
                checks["drive_read"] = 200
            return {
                "status": "verified",
                "checks": checks,
                "token_refreshed": False,
                "email": "must-not-return@example.com",
            }

        monkeypatch.setattr(verification, "verify_google_workspace_connection", verify_google)
        monkeypatch.setattr(
            verification,
            "decrypt_secret",
            lambda _value: json.dumps({"refresh_token": "refresh-token"}),
        )
        from app.google_workspace import GOOGLE_DATA_SCOPES

        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="google-workspace-oauth",
                    name="Google Workspace",
                    base_url="https://www.googleapis.com",
                    connector_type="oauth",
                    auth_type="none",
                    enabled=True,
                    connection_status="connected",
                ),
                _access("google-workspace-oauth", ["search_gmail", "search_drive"]),
                WorkspaceOAuthAccount(
                    id="google",
                    provider="google",
                    account_subject="subject",
                    account_email="owner@example.com",
                    granted_scopes=list(GOOGLE_DATA_SCOPES),
                    credential_encrypted="encrypted-google-token",
                    token_expires_at=datetime.now(timezone.utc),
                ),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="google-workspace-oauth",
                agent_id="verification-agent",
            )

            assert result["status"] == "verified"
            assert result["http_statuses"] == {"gmail_read": 200, "drive_read": 200}
            assert result["token_refreshed"] is False
            assert "must-not-return@example.com" not in str(result)
            assert calls == [("google", True, True)]
            action = await session.scalar(select(AgentToolAction))
            assert "must-not-return@example.com" not in str(action.result)

        await engine.dispose()

    asyncio.run(scenario())



def test_google_verification_checks_only_the_services_granted_to_the_selected_agent(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        calls = []

        async def verify_google(session, account, *, verify_gmail=True, verify_drive=True):
            calls.append((verify_gmail, verify_drive))
            return {
                "status": "verified",
                "checks": {"gmail_read": 200} if verify_gmail else {"drive_read": 200},
                "token_refreshed": False,
            }

        monkeypatch.setattr(verification, "verify_google_workspace_connection", verify_google)
        monkeypatch.setattr(
            verification,
            "decrypt_secret",
            lambda _value: json.dumps({"refresh_token": "refresh-token"}),
        )
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="google-workspace-oauth",
                    name="Google Workspace",
                    base_url="https://www.googleapis.com",
                    connector_type="oauth",
                    auth_type="none",
                    enabled=True,
                    connection_status="connected",
                ),
                _access("google-workspace-oauth", ["search_gmail"]),
                WorkspaceOAuthAccount(
                    id="google",
                    provider="google",
                    account_subject="subject",
                    account_email="owner@example.com",
                    granted_scopes=["https://www.googleapis.com/auth/gmail.readonly"],
                    credential_encrypted="encrypted-google-token",
                    token_expires_at=datetime.now(timezone.utc),
                ),
            ])
            await session.commit()

            result = await verification.verify_agent_connector(
                session,
                integration_id="google-workspace-oauth",
                agent_id="verification-agent",
            )

            assert result["status"] == "verified"
            assert result["checked_operations"] == ["search_gmail"]
            assert result["http_statuses"] == {"gmail_read": 200}
            assert calls == [(True, False)]

        await engine.dispose()

    asyncio.run(scenario())

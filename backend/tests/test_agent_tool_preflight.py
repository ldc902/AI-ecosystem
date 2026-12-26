import asyncio
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import agent_tool_preflight
from app.models import (
    Agent, AgentExecution, AgentIntegrationAccess, AgentToolAction, Base,
    IntegrationConnection, Provider, RunRecord, WorkspaceOAuthAccount,
)


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _agent(agent_id="tool-preflight-agent", name="Tool Preflight Agent"):
    return Agent(
        id=agent_id,
        name=name,
        role="General-purpose agent",
        query="",
        user_question="",
        model="stub/test-model",
        system_prompt="Use only capabilities authorized by the current run.",
        enabled=True,
        web_research_enabled=True,
    )


def _provider():
    return Provider(
        id="tool-preflight-provider",
        provider_type="stub",
        name="Stub Provider",
        enabled=True,
    )


class RecordingOrchestrator:
    def __init__(
        self,
        *,
        action_tool="list_workspace_products",
        action_status="executed",
        verification_status="verified",
    ):
        self.calls = []
        self.action_tool = action_tool
        self.action_status = action_status
        self.verification_status = verification_status

    async def execute(
        self, session, request, *,
        tool_preflight_mode=False,
        model_tool_preflight_mode=False,
    ):
        self.calls.append({
            "request": request,
            "tool_preflight_mode": tool_preflight_mode,
            "model_tool_preflight_mode": model_tool_preflight_mode,
        })
        run = RunRecord(
            id="tool-preflight-run",
            prompt="Read-only tool preflight",
            strategy="workflow",
            status="completed",
            result="{}",
        )
        session.add(run)
        await session.flush()
        result = json.dumps({"products": [{"id": "p-1"}, {"id": "p-2"}]})
        session.add(AgentToolAction(
            id="tool-preflight-action",
            run_id=run.id,
            agent_id=request.agent_ids[0],
            agent_name="Tool Preflight Agent",
            integration_id="internal-products",
            integration_name="Internal product workspace",
            tool_name=self.action_tool,
            operation_id=self.action_tool,
            http_method="INTERNAL",
            path="/api/v1/products",
            arguments={"limit": 5},
            status=self.action_status,
            result=result,
        ))
        session.add(AgentExecution(
            id="tool-preflight-step",
            run_id=run.id,
            agent_id=request.agent_ids[0],
            agent_name="Tool Preflight Agent",
            model="stub/test-model",
            phase="work",
            status="completed",
            input_summary="Read-only product-list test.",
            execution_plan={
                "source": "model",
                "verification": {
                    "schema_version": 1,
                    "status": self.verification_status,
                    "decision": "VERIFIED" if self.verification_status == "verified" else "NOT_RUN",
                    "verified": self.verification_status == "verified",
                    "summary": "Tool result checked.",
                    "checks": [{"criterion": "The read-only tool ran.", "status": "VERIFIED", "evidence": "One action record exists."}]
                    if self.verification_status == "verified" else [],
                    "blockers": [],
                },
            },
            output="Two products listed.",
        ))
        await session.commit()
        return run


def test_agent_tool_preflight_uses_single_agent_read_only_orchestrator_mode(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        runner = RecordingOrchestrator()
        monkeypatch.setattr(agent_tool_preflight, "AgentOrchestrator", lambda: runner)
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()

            result = await agent_tool_preflight.run_agent_tool_preflight(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "passed"
            assert result["code"] == "read_only_tool_dispatch_succeeded"
            assert result["tool_name"] == "list_workspace_products"
            assert result["tool_action_count"] == 1
            assert result["tool_action_status"] == "executed"
            assert result["product_count"] == 2
            assert result["verification_status"] == "verified"
            assert result["model_tool_selection_tested"] is False
            assert result["external_services_used"] is False
            assert result["workspace_products_mutated"] is False
            assert len(runner.calls) == 1
            call = runner.calls[0]
            assert call["tool_preflight_mode"] is True
            request = call["request"]
            assert request.agent_ids == ["tool-preflight-agent"]
            assert request.allow_auto_spawn is False
            assert request.connections == []
            assert request.operating_mode == "unsupervised"
            assert request.agent_queries["tool-preflight-agent"] == agent_tool_preflight.DEFAULT_TASK
        await engine.dispose()

    asyncio.run(scenario())



def test_agent_tool_preflight_forwards_model_selection_mode(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        runner = RecordingOrchestrator()
        monkeypatch.setattr(agent_tool_preflight, "AgentOrchestrator", lambda: runner)
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_tool_preflight.run_agent_tool_preflight(
                session,
                agent_id="tool-preflight-agent",
                model_tool_selection=True,
            )
            assert result["model_tool_selection_tested"] is True
            assert "model selected" in result["message"]
            assert runner.calls[0]["tool_preflight_mode"] is True
            assert runner.calls[0]["model_tool_preflight_mode"] is True
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_tool_preflight_is_partial_when_dispatch_or_verification_is_not_confirmed(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        runner = RecordingOrchestrator(verification_status="unavailable")
        monkeypatch.setattr(agent_tool_preflight, "AgentOrchestrator", lambda: runner)
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_tool_preflight.run_agent_tool_preflight(
                session,
                agent_id="tool-preflight-agent",
            )
            assert result["status"] == "partial"
            assert result["verification_status"] == "unavailable"
            assert result["product_count"] == 2
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_tool_preflight_does_not_start_a_run_without_a_matching_provider(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        def unexpected_runner():
            raise AssertionError("The orchestrator must not run without an enabled matching provider.")

        monkeypatch.setattr(agent_tool_preflight, "AgentOrchestrator", unexpected_runner)
        async with sessions() as session:
            session.add(_agent())
            await session.commit()
            result = await agent_tool_preflight.run_agent_tool_preflight(
                session,
                agent_id="tool-preflight-agent",
            )
            assert result["status"] == "failed"
            assert result["code"] == "no_enabled_matching_provider"
            assert result["provider_type"] == "stub"
            assert await session.scalar(select(RunRecord)) is None
        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_tool_preflight_runs_sequential_stable_batches_and_offsets(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        calls = []

        async def run_one(
            session, *, agent_id=None, model_tool_selection=False, llm_service=None
        ):
            calls.append(agent_id)
            return {
                "status": "passed",
                "agent_id": agent_id,
                "duration_ms": 25,
            }

        monkeypatch.setattr(agent_tool_preflight, "run_agent_tool_preflight", run_one)
        async with sessions() as session:
            session.add_all([
                _agent("agent-c", "Agent C"),
                _agent("agent-a", "Agent A"),
                _agent("agent-b", "Agent B"),
            ])
            await session.commit()

            first = await agent_tool_preflight.run_all_agents_tool_preflight(
                session,
                max_agents=2,
            )
            second = await agent_tool_preflight.run_all_agents_tool_preflight(
                session,
                max_agents=2,
                offset=first["next_offset"],
            )

            assert first["status"] == "partial"
            assert first["batch_status"] == "passed"
            assert first["selected_agent_count"] == 2
            assert first["agents_remaining_after_batch"] == 1
            assert first["next_offset"] == 2
            assert second["status"] == "partial"
            assert second["batch_status"] == "passed"
            assert second["selected_agent_count"] == 1
            assert second["next_offset"] is None
            assert calls == ["agent-a", "agent-b", "agent-c"]
        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_tool_preflight_rejects_invalid_bounds_and_empty_population():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            empty = await agent_tool_preflight.run_all_agents_tool_preflight(session)
            assert empty["status"] == "failed"
            assert empty["code"] == "no_enabled_agent"
            for value in (0, 4, True, "2"):
                try:
                    await agent_tool_preflight.run_all_agents_tool_preflight(
                        session,
                        max_agents=value,
                    )
                except ValueError:
                    pass
                else:
                    raise AssertionError("Invalid max_agents value was accepted.")
            for value in (-1, True, "1"):
                try:
                    await agent_tool_preflight.run_all_agents_tool_preflight(
                        session,
                        offset=value,
                    )
                except ValueError:
                    pass
                else:
                    raise AssertionError("Invalid offset was accepted.")
        await engine.dispose()

    asyncio.run(scenario())



def test_all_agent_tool_preflight_isolates_unexpected_agent_errors(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        called = []

        async def run_one(
            session, *, agent_id=None, model_tool_selection=False, llm_service=None
        ):
            called.append(agent_id)
            if agent_id == "agent-b":
                raise RuntimeError("private orchestration diagnostic detail")
            return {"status": "passed", "agent_id": agent_id, "duration_ms": 25}

        monkeypatch.setattr(agent_tool_preflight, "run_agent_tool_preflight", run_one)
        async with sessions() as session:
            for agent_id in ("agent-c", "agent-a", "agent-b"):
                session.add(_agent(agent_id, agent_id))
            await session.commit()

            result = await agent_tool_preflight.run_all_agents_tool_preflight(session)

            assert result["status"] == "partial"
            assert result["selected_agent_count"] == 3
            assert result["passed_agent_count"] == 2
            assert result["failed_agent_count"] == 1
            assert called == ["agent-a", "agent-b", "agent-c"]
            failed = next(item for item in result["results"] if item["agent_id"] == "agent-b")
            assert failed["code"] == "agent_tool_preflight_internal_error"
            assert failed["error_type"] == "RuntimeError"
            assert "private orchestration diagnostic detail" not in str(result)
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_integration_readiness_reports_read_access_without_implicitly_granting_writes():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="mcp-readiness",
                    name="Project MCP",
                    base_url="https://mcp.example.com/mcp",
                    remote_url="https://mcp.example.com/mcp",
                    connector_type="mcp",
                    mcp_tools=[
                        {
                            "name": "list_projects",
                            "description": "List projects",
                            "annotations": {"readOnlyHint": True},
                            "input_schema": {"type": "object", "properties": {}},
                        },
                        {
                            "name": "create_project",
                            "description": "Create a project",
                            "annotations": {},
                            "input_schema": {"type": "object", "properties": {}},
                        },
                    ],
                    connection_status="connected",
                    auth_type="none",
                    enabled=True,
                ),
                AgentIntegrationAccess(
                    id="mcp-readiness-access",
                    agent_id="tool-preflight-agent",
                    integration_id="mcp-readiness",
                    allowed_operations=["list_projects", "create_project"],
                    allowed_write_operations=[],
                    allow_write=False,
                    permissions_initialized=True,
                ),
            ])
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "ready"
            assert result["integration_count"] == 1
            item = result["integrations"][0]
            assert item["readiness_status"] == "ready"
            assert item["authorized_read_operation_count"] == 1
            assert item["authorized_write_operation_count"] == 0
            assert item["write_operations_requiring_owner_grant_count"] == 1
            assert item["read_operation_ids"] == ["list_projects"]
            assert item["write_operation_ids"] == []
            assert result["external_connectivity_tested"] is False
            assert result["write_actions_executed"] is False
            assert result["credential_material_returned"] is False

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_integration_readiness_blocks_missing_api_credentials():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        spec = {
            "openapi": "3.0.1",
            "info": {"title": "Catalog", "version": "1.0"},
            "paths": {
                "/items": {
                    "get": {
                        "operationId": "list_items",
                        "summary": "List items",
                        "responses": {"200": {"description": "OK"}},
                    }
                }
            },
        }
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="openapi-readiness",
                    name="Catalog API",
                    base_url="https://catalog.example.com",
                    connector_type="openapi",
                    openapi_spec=spec,
                    auth_type="api_key",
                    credential_encrypted=None,
                    connection_status="connected",
                    enabled=True,
                ),
                AgentIntegrationAccess(
                    id="openapi-readiness-access",
                    agent_id="tool-preflight-agent",
                    integration_id="openapi-readiness",
                    allowed_operations=["list_items"],
                    allowed_write_operations=[],
                    allow_write=False,
                    permissions_initialized=True,
                ),
            ])
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "blocked"
            item = result["integrations"][0]
            assert item["credential_state"] == "missing"
            assert "credential_missing" in item["blockers"]
            assert item["authorized_read_operation_count"] == 1
            assert item["readiness_status"] == "blocked"

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_integration_readiness_never_exposes_unreadable_credential_details(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        def fail_decrypt(_value):
            raise ValueError("secret ciphertext internals")

        monkeypatch.setattr(agent_tool_preflight, "decrypt_secret", fail_decrypt)
        spec = {
            "openapi": "3.0.1",
            "info": {"title": "Catalog", "version": "1.0"},
            "paths": {
                "/items": {
                    "get": {
                        "operationId": "list_items",
                        "summary": "List items",
                        "responses": {"200": {"description": "OK"}},
                    }
                }
            },
        }
        async with sessions() as session:
            session.add_all([
                _agent(),
                IntegrationConnection(
                    id="openapi-unreadable",
                    name="Protected Catalog API",
                    base_url="https://catalog.example.com",
                    connector_type="openapi",
                    openapi_spec=spec,
                    auth_type="api_key",
                    credential_encrypted="encrypted-test-value",
                    connection_status="connected",
                    enabled=True,
                ),
                AgentIntegrationAccess(
                    id="openapi-unreadable-access",
                    agent_id="tool-preflight-agent",
                    integration_id="openapi-unreadable",
                    allowed_operations=["list_items"],
                    allowed_write_operations=[],
                    allow_write=False,
                    permissions_initialized=True,
                ),
            ])
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "blocked"
            assert result["integrations"][0]["credential_state"] == "unreadable"
            assert "credential_unreadable" in result["integrations"][0]["blockers"]
            assert "secret ciphertext internals" not in str(result)
            assert "encrypted-test-value" not in str(result)

        await engine.dispose()

    asyncio.run(scenario())


def _openai_image_readiness_rows(
    *,
    provider_enabled=True,
    api_base="https://api.openai.com/v1",
    api_key_encrypted="native-openai-ciphertext",
):
    return [
        _agent(),
        Provider(
            id="native-openai-provider",
            provider_type="openai",
            name="OpenAI",
            api_base=api_base,
            api_key_encrypted=api_key_encrypted,
            enabled=provider_enabled,
        ),
        IntegrationConnection(
            id="openai-image-generator",
            name="OpenAI GPT Image",
            base_url="https://api.openai.com/v1",
            connector_type="builtin",
            auth_type="none",
            enabled=True,
            connection_status="connected",
        ),
        AgentIntegrationAccess(
            id="openai-image-readiness-access",
            agent_id="tool-preflight-agent",
            integration_id="openai-image-generator",
            allowed_operations=[
                "generate_workspace_image",
                "generate_workspace_animation",
            ],
            allowed_write_operations=[],
            allow_write=False,
            permissions_initialized=True,
        ),
    ]


def test_agent_integration_readiness_checks_native_credentials_and_task_scoped_generation(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(
            agent_tool_preflight,
            "decrypt_secret",
            lambda value: "test-openai-api-key",
        )
        async with sessions() as session:
            session.add_all(_openai_image_readiness_rows())
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "ready"
            item = result["integrations"][0]
            assert item["credential_state"] == "available"
            assert item["readiness_status"] == "ready"
            assert item["authorized_read_operation_count"] == 0
            assert item["authorized_generate_operation_count"] == 2
            assert item["authorized_write_operation_count"] == 0
            assert item["write_operations_requiring_owner_grant_count"] == 0
            assert set(item["generate_operation_ids"]) == {
                "generate_workspace_image",
                "generate_workspace_animation",
            }
            assert item["write_operation_ids"] == []
            assert "test-openai-api-key" not in str(result)

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_integration_readiness_blocks_stale_native_card_when_provider_is_disabled(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(
            agent_tool_preflight,
            "decrypt_secret",
            lambda value: "test-openai-api-key",
        )
        async with sessions() as session:
            session.add_all(_openai_image_readiness_rows(provider_enabled=False))
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "blocked"
            item = result["integrations"][0]
            assert item["enabled"] is True
            assert item["connection_status"] == "connected"
            assert item["credential_state"] == "provider_disabled"
            assert "credential_provider_disabled" in item["blockers"]
            assert item["readiness_status"] == "blocked"

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_integration_readiness_blocks_native_provider_with_unapproved_endpoint(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(
            agent_tool_preflight,
            "decrypt_secret",
            lambda value: "test-openai-api-key",
        )
        async with sessions() as session:
            session.add_all(_openai_image_readiness_rows(
                api_base="https://untrusted.example/v1",
            ))
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "blocked"
            item = result["integrations"][0]
            assert item["credential_state"] == "invalid_provider_configuration"
            assert "credential_invalid_provider_configuration" in item["blockers"]
            assert item["authorized_generate_operation_count"] == 2
            assert item["readiness_status"] == "blocked"

        await engine.dispose()

    asyncio.run(scenario())


def test_agent_integration_readiness_blocks_native_provider_without_key():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add_all(_openai_image_readiness_rows(api_key_encrypted=None))
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "blocked"
            item = result["integrations"][0]
            assert item["credential_state"] == "missing"
            assert "credential_missing" in item["blockers"]

        await engine.dispose()

    asyncio.run(scenario())



def _google_oauth_readiness_rows(*, scopes=None, token_expires_at=None):
    from app.google_workspace import GOOGLE_DATA_SCOPES

    granted_scopes = list(GOOGLE_DATA_SCOPES) if scopes is None else scopes
    return [
        _agent(),
        IntegrationConnection(
            id="google-workspace-oauth",
            name="Google Workspace",
            base_url="https://www.googleapis.com",
            connector_type="oauth",
            auth_type="none",
            connection_status="connected",
            enabled=True,
        ),
        AgentIntegrationAccess(
            id="google-oauth-readiness-access",
            agent_id="tool-preflight-agent",
            integration_id="google-workspace-oauth",
            allowed_operations=["search_gmail", "search_drive"],
            allowed_write_operations=[],
            allow_write=False,
            permissions_initialized=True,
        ),
        WorkspaceOAuthAccount(
            id="google",
            provider="google",
            account_subject="google-subject",
            account_email="owner@example.com",
            granted_scopes=granted_scopes,
            credential_encrypted="google-ciphertext",
            token_expires_at=token_expires_at,
        ),
    ]


def test_google_oauth_readiness_blocks_missing_required_data_scope(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(
            agent_tool_preflight,
            "decrypt_secret",
            lambda _value: json.dumps({"refresh_token": "test-refresh-token"}),
        )
        async with sessions() as session:
            session.add_all(_google_oauth_readiness_rows(
                scopes=["https://www.googleapis.com/auth/gmail.readonly"],
                token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            ))
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "blocked"
            item = result["integrations"][0]
            assert item["credential_state"] == "available"
            assert item["oauth_scope_state"] == "insufficient"
            assert item["oauth_missing_scopes"] == [
                "https://www.googleapis.com/auth/drive.readonly"
            ]
            assert item["oauth_access_token_state"] == "valid"
            assert "oauth_scopes_insufficient" in item["blockers"]
            assert item["readiness_status"] == "blocked"
            assert "test-refresh-token" not in str(result)
            assert "google-ciphertext" not in str(result)

        await engine.dispose()

    asyncio.run(scenario())


def test_google_oauth_readiness_treats_expired_access_token_as_refresh_due_not_missing_credential(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(
            agent_tool_preflight,
            "decrypt_secret",
            lambda _value: json.dumps({"refresh_token": "test-refresh-token"}),
        )
        async with sessions() as session:
            session.add_all(_google_oauth_readiness_rows(
                token_expires_at=datetime.now(timezone.utc) - timedelta(minutes=5),
            ))
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "ready"
            item = result["integrations"][0]
            assert item["credential_state"] == "available"
            assert item["oauth_scope_state"] == "sufficient"
            assert item["oauth_missing_scopes"] == []
            assert item["oauth_access_token_state"] == "expired"
            assert item["oauth_token_expires_at"] is not None
            assert item["readiness_status"] == "ready"
            assert item["blockers"] == []

        await engine.dispose()

    asyncio.run(scenario())


def test_google_oauth_readiness_reports_unknown_expiry_without_blocking_valid_refresh_grant(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(
            agent_tool_preflight,
            "decrypt_secret",
            lambda _value: json.dumps({"refresh_token": "test-refresh-token"}),
        )
        async with sessions() as session:
            session.add_all(_google_oauth_readiness_rows(token_expires_at=None))
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "ready"
            item = result["integrations"][0]
            assert item["oauth_scope_state"] == "sufficient"
            assert item["oauth_access_token_state"] == "unknown"
            assert item["oauth_token_expires_at"] is None

        await engine.dispose()

    asyncio.run(scenario())



def test_google_oauth_readiness_blocks_missing_refresh_token_even_with_required_scopes(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(
            agent_tool_preflight,
            "decrypt_secret",
            lambda _value: json.dumps({"access_token": "cached-access-token"}),
        )
        async with sessions() as session:
            session.add_all(_google_oauth_readiness_rows(
                token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            ))
            await session.commit()

            result = await agent_tool_preflight.summarize_agent_integration_readiness(
                session,
                agent_id="tool-preflight-agent",
            )

            assert result["status"] == "blocked"
            item = result["integrations"][0]
            assert item["credential_state"] == "incomplete"
            assert item["oauth_scope_state"] == "sufficient"
            assert item["oauth_access_token_state"] == "valid"
            assert "credential_incomplete" in item["blockers"]
            assert item["readiness_status"] == "blocked"
            assert "cached-access-token" not in str(result)

        await engine.dispose()

    asyncio.run(scenario())

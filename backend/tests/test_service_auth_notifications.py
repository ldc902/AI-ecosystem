import asyncio
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app import main
from app.models import Agent
from app.schemas import RunCreate

def test_github_oauth_start_redirects_with_repo_scope_and_http_only_state_cookie(monkeypatch):
    monkeypatch.setattr(main.settings, "github_oauth_client_id", "client-id")
    monkeypatch.setattr(main.settings, "github_oauth_client_secret", "client-secret")
    monkeypatch.setattr(main.settings, "github_oauth_redirect_uri", "http://localhost:8080/api/v1/auth/github/callback")
    monkeypatch.setattr(main.settings, "app_env", "development")
    response = asyncio.run(main.start_github_oauth())
    assert response.status_code == 302
    params = parse_qs(urlparse(response.headers["location"]).query)
    assert params["client_id"] == ["client-id"]
    assert params["scope"] == ["repo"]
    assert params["redirect_uri"] == ["http://localhost:8080/api/v1/auth/github/callback"]
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert main.GITHUB_OAUTH_STATE_COOKIE in cookie

def test_github_oauth_start_reports_missing_server_configuration(monkeypatch):
    monkeypatch.setattr(main.settings, "github_oauth_client_id", None)
    monkeypatch.setattr(main.settings, "github_oauth_client_secret", None)
    monkeypatch.setattr(main.settings, "github_oauth_redirect_uri", None)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.start_github_oauth())
    assert error.value.status_code == 503
    assert "GITHUB_OAUTH_CLIENT_ID" in error.value.detail

def test_github_oauth_callback_rejects_state_mismatch_before_network_or_storage():
    request = SimpleNamespace(cookies={main.GITHUB_OAUTH_STATE_COOKIE: "cookie-state"})
    session = SimpleNamespace(scalar=AsyncMock(), add=Mock(), commit=AsyncMock(), rollback=AsyncMock())
    response = asyncio.run(main.github_oauth_callback(request=request, code="code", state="wrong", error=None, session=session))
    assert response.status_code == 303
    assert "status=state_error" in response.headers["location"]
    session.scalar.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


def test_reconnecting_plugin_resolves_dismissed_pause_and_schedules_original_run(monkeypatch):
    integration = SimpleNamespace(
        id="calendar-integration",
        credential_encrypted=None,
        auth_type="none",
        credential_header="Authorization",
        credential_prefix="Bearer ",
        connection_status="needs_auth",
        enabled=True,
        last_connected_at=None,
        updated_at=None,
    )
    notifications = [
        SimpleNamespace(id="active-notice", run_id="run-active", status="active"),
        SimpleNamespace(id="dismissed-notice", run_id="run-dismissed", status="dismissed"),
    ]
    scheduled = []

    class ScalarResults:
        def all(self):
            return notifications

    session = SimpleNamespace(
        get=AsyncMock(return_value=integration),
        scalars=AsyncMock(return_value=ScalarResults()),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    monkeypatch.setattr(main, "encrypt_secret", lambda value: "encrypted:" + value)
    monkeypatch.setattr(main, "integration_output", lambda value: value)
    monkeypatch.setattr(main, "schedule_paused_run_resume", scheduled.append)
    payload = SimpleNamespace(
        credential="calendar-secret",
        auth_type="bearer",
        credential_header="Authorization",
        credential_prefix="Bearer ",
    )

    result = asyncio.run(
        main.reconnect_integration_credential("calendar-integration", payload, session)
    )

    assert result is integration
    assert integration.credential_encrypted == "encrypted:calendar-secret"
    assert integration.connection_status == "connected"
    assert all(item.status == "resolved" for item in notifications)
    assert set(scheduled) == {"run-active", "run-dismissed"}
    session.commit.assert_awaited_once()


def test_github_oauth_resolves_dismissed_pause_and_schedules_original_run(monkeypatch):
    monkeypatch.setattr(main.settings, "github_oauth_client_id", "client-id")
    monkeypatch.setattr(main.settings, "github_oauth_client_secret", "client-secret")
    monkeypatch.setattr(
        main.settings,
        "github_oauth_redirect_uri",
        "http://localhost:8080/api/v1/auth/github/callback",
    )
    monkeypatch.setattr(main.settings, "app_env", "development")

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeOAuthClient:
        def __init__(self, **kwargs):
            self.options = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def post(self, url, **kwargs):
            assert url == main.GITHUB_OAUTH_TOKEN_URL
            return FakeResponse({"access_token": "github-oauth-token"})

        async def get(self, url, **kwargs):
            assert url == main.GITHUB_API_URL + "/user"
            return FakeResponse({"login": "test-user"})

    notifications = [
        SimpleNamespace(id="github-active", run_id="run-active", status="active"),
        SimpleNamespace(id="github-dismissed", run_id="run-dismissed", status="dismissed"),
    ]
    scheduled = []

    class ScalarResults:
        def all(self):
            return notifications

    session = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        scalars=AsyncMock(return_value=ScalarResults()),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
    )
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeOAuthClient)
    monkeypatch.setattr(main, "encrypt_secret", lambda value: "encrypted:" + value)
    monkeypatch.setattr(main, "schedule_paused_run_resume", scheduled.append)

    request = SimpleNamespace(
        cookies={main.GITHUB_OAUTH_STATE_COOKIE: "matching-state"}
    )
    response = asyncio.run(
        main.github_oauth_callback(
            request=request,
            code="oauth-code",
            state="matching-state",
            error=None,
            session=session,
        )
    )

    assert response.status_code == 303
    assert "status=connected" in response.headers["location"]
    assert all(item.status == "resolved" for item in notifications)
    assert set(scheduled) == {"run-active", "run-dismissed"}
    session.commit.assert_awaited_once()


def test_paused_run_resume_task_is_retained_and_deduplicated(monkeypatch):
    async def scenario():
        run_id = "run-retained-resume"
        started = asyncio.Event()
        finish = asyncio.Event()
        calls = []

        async def resume_waiting_run(requested_run_id, session_factory):
            calls.append((requested_run_id, session_factory))
            started.set()
            await finish.wait()

        monkeypatch.setattr(
            main.orchestrator, "resume_waiting_run", resume_waiting_run
        )
        main._paused_run_resume_tasks.pop(run_id, None)

        main.schedule_paused_run_resume(None)
        assert run_id not in main._paused_run_resume_tasks

        main.schedule_paused_run_resume(run_id)
        task = main._paused_run_resume_tasks[run_id]
        await started.wait()

        # Repeated callbacks for the same run must not start competing workers.
        main.schedule_paused_run_resume(run_id)
        assert main._paused_run_resume_tasks[run_id] is task
        assert len(calls) == 1
        assert calls[0] == (run_id, main.SessionLocal)

        finish.set()
        await task
        await asyncio.sleep(0)
        assert run_id not in main._paused_run_resume_tasks

    asyncio.run(scenario())


def test_start_run_persists_a_queued_run_and_schedules_background_execution(monkeypatch):
    agent = Agent(
        id="queued-agent",
        name="Decision maker",
        role="Decision maker",
        model="ollama/qwen3:1.7b",
        system_prompt="You choose available tools.",
        query="Check the connected GitHub account.",
        enabled=True,
        web_research_enabled=False,
    )

    class ScalarResults:
        def all(self):
            return [agent]

    session = SimpleNamespace(
        scalars=AsyncMock(return_value=ScalarResults()),
        add=Mock(),
        commit=AsyncMock(),
        refresh=AsyncMock(),
    )
    scheduled = []
    monkeypatch.setattr(
        main,
        "schedule_queued_run",
        lambda run_id, payload: scheduled.append((run_id, payload)),
    )

    payload = RunCreate(agent_ids=["queued-agent"], connections=[])
    run = asyncio.run(main.start_run(payload, session))
    stored = session.add.call_args.args[0]

    assert run is stored
    assert run.id
    assert run.status == "queued"
    assert run.prompt == "Check the connected GitHub account."
    assert run.execution_state["request"] == payload.model_dump(mode="json")
    assert scheduled == [(run.id, payload)]
    session.commit.assert_awaited_once()
    session.refresh.assert_awaited_once_with(run, attribute_names=["steps"])

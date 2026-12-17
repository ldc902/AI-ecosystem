import asyncio
import json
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
    assert params["prompt"] == ["select_account"]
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
    assert session.commit.await_count == 1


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
        def __init__(self, items):
            self.items = items

        def all(self):
            return self.items

    existing_github_provider = SimpleNamespace(
        provider_type="github",
        name="GitHub account (@previous-account)",
        api_base=main.GITHUB_API_URL,
        api_key_encrypted="encrypted:old-token",
        enabled=True,
        updated_at=None,
    )
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=existing_github_provider),
        scalars=AsyncMock(side_effect=[
            ScalarResults(notifications),  # existing auth notifications are queried first
            ScalarResults([]),             # no native GitHub Tools row in this fixture
        ]),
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
    assert existing_github_provider.name == "GitHub account (@test-user)"
    assert existing_github_provider.api_key_encrypted == "encrypted:github-oauth-token"
    assert existing_github_provider.enabled is True
    session.add.assert_not_called()
    assert all(item.status == "resolved" for item in notifications)
    assert set(scheduled) == {"run-active", "run-dismissed"}
    session.commit.assert_awaited_once()


def test_github_disconnect_clears_the_single_workspace_credential():
    provider = SimpleNamespace(
        api_key_encrypted="encrypted:github-token",
        enabled=True,
        name="GitHub account (@test-user)",
        api_base=main.GITHUB_API_URL,
        updated_at=None,
    )
    class ScalarResults:
        def all(self):
            return []

    session = SimpleNamespace(
        scalar=AsyncMock(return_value=provider),
        scalars=AsyncMock(return_value=ScalarResults()),
        commit=AsyncMock(),
    )

    result = asyncio.run(main.disconnect_github_oauth(session))

    assert result == {"disconnected": True}
    assert provider.api_key_encrypted is None
    assert provider.enabled is False
    assert provider.name == "GitHub account"
    session.commit.assert_awaited_once()


def test_github_disconnect_is_idempotent_when_no_account_is_connected():
    class ScalarResults:
        def all(self):
            return []

    session = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        scalars=AsyncMock(return_value=ScalarResults()),
        commit=AsyncMock(),
    )

    result = asyncio.run(main.disconnect_github_oauth(session))

    assert result == {"disconnected": True}
    # The disconnect path still checks and invalidates a possibly stale native
    # integration row even if the separate Provider credential is already gone.
    session.commit.assert_awaited_once()


def test_github_provider_is_managed_only_through_oauth_not_manual_tokens():
    create_session = SimpleNamespace(scalar=AsyncMock())
    with pytest.raises(HTTPException) as create_error:
        asyncio.run(
            main.create_provider(
                payload=SimpleNamespace(provider_type="github"),
                session=create_session,
            )
        )
    assert create_error.value.status_code == 409
    create_session.scalar.assert_not_awaited()

    github_provider = SimpleNamespace(provider_type="github")
    update_session = SimpleNamespace(get=AsyncMock(return_value=github_provider))
    with pytest.raises(HTTPException) as update_error:
        asyncio.run(
            main.update_provider(
                provider_id="github-provider",
                payload=None,
                session=update_session,
            )
        )
    assert update_error.value.status_code == 409

    delete_session = SimpleNamespace(get=AsyncMock(return_value=github_provider))
    with pytest.raises(HTTPException) as delete_error:
        asyncio.run(main.delete_provider("github-provider", delete_session))
    assert delete_error.value.status_code == 409
    delete_session.get.assert_awaited_once_with(main.Provider, "github-provider")


def test_paused_run_resume_task_is_retained_and_deduplicated(monkeypatch):
    async def scenario():
        run_id = "run-retained-resume"
        started = asyncio.Event()
        finish = asyncio.Event()
        calls = []

        async def resume_waiting_run(
            requested_run_id,
            session_factory,
            *,
            worker_lease_token=None,
        ):
            calls.append((requested_run_id, session_factory, worker_lease_token))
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
        assert calls[0][:2] == (run_id, main.SessionLocal)
        assert calls[0][2]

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


def test_google_oauth_start_uses_owner_consent_state_pkce_and_read_only_scopes(monkeypatch):
    import base64
    import hashlib
    from http.cookies import SimpleCookie

    monkeypatch.setattr(main.settings, "google_oauth_client_id", "google-client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", "google-secret")
    monkeypatch.setattr(
        main.settings,
        "google_oauth_redirect_uri",
        "http://localhost:8080/api/v1/auth/google/callback",
    )
    monkeypatch.setattr(main.settings, "app_env", "development")

    response = asyncio.run(main.start_google_oauth())
    assert response.status_code == 302
    params = parse_qs(urlparse(response.headers["location"]).query)
    assert params["client_id"] == ["google-client"]
    assert params["response_type"] == ["code"]
    assert params["access_type"] == ["offline"]
    assert params["code_challenge_method"] == ["S256"]
    assert "https://www.googleapis.com/auth/gmail.readonly" in params["scope"][0]
    assert "https://www.googleapis.com/auth/drive.readonly" in params["scope"][0]
    assert "gmail.modify" not in params["scope"][0]
    assert "drive" in params["scope"][0]

    cookies = {}
    for name, value in response.raw_headers:
        if name.lower() != b"set-cookie":
            continue
        parsed = SimpleCookie()
        parsed.load(value.decode("latin-1"))
        for key, morsel in parsed.items():
            cookies[key] = morsel
    state = cookies[main.GOOGLE_OAUTH_STATE_COOKIE]
    verifier = cookies[main.GOOGLE_OAUTH_VERIFIER_COOKIE]
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.value.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    assert params["state"] == [state.value]
    assert params["code_challenge"] == [expected]
    assert all("httponly" in item.lower() and "samesite=lax" in item.lower()
               for name, item in ((k, v.OutputString()) for k, v in cookies.items()))


def test_google_oauth_start_requires_all_server_credentials(monkeypatch):
    monkeypatch.setattr(main.settings, "google_oauth_client_id", "client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", None)
    monkeypatch.setattr(main.settings, "google_oauth_redirect_uri", None)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.start_google_oauth())
    assert error.value.status_code == 503
    assert "GOOGLE_OAUTH_CLIENT_ID" in error.value.detail


def test_google_oauth_callback_rejects_state_mismatch_before_network_or_storage():
    request = SimpleNamespace(cookies={
        main.GOOGLE_OAUTH_STATE_COOKIE: "cookie-state",
        main.GOOGLE_OAUTH_VERIFIER_COOKIE: "pkce-verifier",
    })
    session = SimpleNamespace(
        get=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        scalars=AsyncMock(),
    )
    response = asyncio.run(main.google_oauth_callback(
        request=request, code="authorization-code", state="wrong-state",
        error=None, session=session,
    ))
    assert response.status_code == 303
    assert "status=state_error" in response.headers["location"]
    session.get.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


def test_google_oauth_callback_encrypts_offline_grant_and_resolves_paused_runs(monkeypatch):
    monkeypatch.setattr(main.settings, "google_oauth_client_id", "google-client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", "google-secret")
    monkeypatch.setattr(
        main.settings,
        "google_oauth_redirect_uri",
        "http://localhost:8080/api/v1/auth/google/callback",
    )
    monkeypatch.setattr(main.settings, "app_env", "development")
    scopes = " ".join(main.GOOGLE_OAUTH_SCOPES)

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload
            self.status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeOAuthClient:
        def __init__(self, **kwargs):
            self.options = kwargs
            self.token_request = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def post(self, url, **kwargs):
            assert url == main.GOOGLE_TOKEN_URL
            self.token_request = kwargs["data"]
            assert self.token_request["code_verifier"] == "test-pkce-verifier"
            return FakeResponse({
                "access_token": "google-access-token",
                "refresh_token": "google-refresh-token",
                "expires_in": 3600,
                "scope": scopes,
                "token_type": "Bearer",
            })

        async def get(self, url, **kwargs):
            assert url == main.GOOGLE_USERINFO_URL
            assert kwargs["headers"]["Authorization"] == "Bearer google-access-token"
            return FakeResponse({
                "sub": "google-subject-123",
                "email": "owner@example.com",
                "email_verified": True,
            })

    notifications = [
        SimpleNamespace(run_id="run-active", status="active"),
        SimpleNamespace(run_id="run-dismissed", status="dismissed"),
    ]

    class ScalarResults:
        def all(self):
            return notifications

    session = SimpleNamespace(
        get=AsyncMock(return_value=None),
        scalars=AsyncMock(return_value=ScalarResults()),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
    )
    scheduled = []
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeOAuthClient)
    monkeypatch.setattr(main, "encrypt_secret", lambda value: "encrypted-token-document")
    monkeypatch.setattr(main, "schedule_paused_run_resume", scheduled.append)

    request = SimpleNamespace(cookies={
        main.GOOGLE_OAUTH_STATE_COOKIE: "matching-state",
        main.GOOGLE_OAUTH_VERIFIER_COOKIE: "test-pkce-verifier",
    })
    response = asyncio.run(main.google_oauth_callback(
        request=request,
        code="authorization-code",
        state="matching-state",
        error=None,
        session=session,
    ))

    assert response.status_code == 303
    assert "status=connected" in response.headers["location"]
    assert len(session.add.call_args_list) == 1
    account = session.add.call_args.args[0]
    assert account.id == "google"
    assert account.account_email == "owner@example.com"
    assert "google-refresh-token" not in account.credential_encrypted
    assert set(account.granted_scopes) == set(scopes.split())
    assert all(item.status == "resolved" for item in notifications)
    assert set(scheduled) == {"run-active", "run-dismissed"}
    session.commit.assert_awaited_once()


def test_google_oauth_callback_requires_gmail_and_drive_scopes(monkeypatch):
    monkeypatch.setattr(main.settings, "google_oauth_client_id", "google-client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", "google-secret")
    monkeypatch.setattr(
        main.settings, "google_oauth_redirect_uri",
        "http://localhost:8080/api/v1/auth/google/callback",
    )
    monkeypatch.setattr(main.settings, "app_env", "development")

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"access_token": "token", "scope": "openid email profile"}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return FakeResponse()

    session = SimpleNamespace(
        get=AsyncMock(), add=Mock(), commit=AsyncMock(), rollback=AsyncMock()
    )
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    request = SimpleNamespace(cookies={
        main.GOOGLE_OAUTH_STATE_COOKIE: "state",
        main.GOOGLE_OAUTH_VERIFIER_COOKIE: "verifier",
    })
    response = asyncio.run(main.google_oauth_callback(
        request=request, code="code", state="state", error=None, session=session
    ))
    assert "status=scope_error" in response.headers["location"]
    session.get.assert_not_awaited()
    session.add.assert_not_called()


def test_google_oauth_status_never_returns_stored_tokens():
    account = SimpleNamespace(
        account_email="owner@example.com",
        granted_scopes=["gmail.readonly", "drive.readonly"],
        connected_at=None,
        credential_encrypted="secret-ciphertext",
    )
    session = SimpleNamespace(get=AsyncMock(return_value=account))
    result = asyncio.run(main.google_oauth_status(session))
    assert result["connected"] is True
    assert result["account_email"] == "owner@example.com"
    assert "credential_encrypted" not in result
    assert "refresh_token" not in result


def test_google_oauth_start_uses_owner_consent_state_pkce_and_read_only_scopes(monkeypatch):
    import base64
    import hashlib
    from http.cookies import SimpleCookie

    monkeypatch.setattr(main.settings, "google_oauth_client_id", "google-client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", "google-secret")
    monkeypatch.setattr(
        main.settings,
        "google_oauth_redirect_uri",
        "http://localhost:8080/api/v1/auth/google/callback",
    )
    monkeypatch.setattr(main.settings, "app_env", "development")

    response = asyncio.run(main.start_google_oauth())
    assert response.status_code == 302
    params = parse_qs(urlparse(response.headers["location"]).query)
    assert params["client_id"] == ["google-client"]
    assert params["response_type"] == ["code"]
    assert params["access_type"] == ["offline"]
    assert params["code_challenge_method"] == ["S256"]
    assert "https://www.googleapis.com/auth/gmail.readonly" in params["scope"][0]
    assert "https://www.googleapis.com/auth/drive.readonly" in params["scope"][0]
    assert "gmail.modify" not in params["scope"][0]
    assert "drive" in params["scope"][0]

    cookies = {}
    for name, value in response.raw_headers:
        if name.lower() != b"set-cookie":
            continue
        parsed = SimpleCookie()
        parsed.load(value.decode("latin-1"))
        for key, morsel in parsed.items():
            cookies[key] = morsel
    state = cookies[main.GOOGLE_OAUTH_STATE_COOKIE]
    verifier = cookies[main.GOOGLE_OAUTH_VERIFIER_COOKIE]
    expected = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.value.encode("ascii")).digest()
    ).decode("ascii").rstrip("=")
    assert params["state"] == [state.value]
    assert params["code_challenge"] == [expected]
    assert all("httponly" in item.lower() and "samesite=lax" in item.lower()
               for name, item in ((k, v.OutputString()) for k, v in cookies.items()))


def test_google_oauth_start_requires_all_server_credentials(monkeypatch):
    monkeypatch.setattr(main.settings, "google_oauth_client_id", "client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", None)
    monkeypatch.setattr(main.settings, "google_oauth_redirect_uri", None)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.start_google_oauth())
    assert error.value.status_code == 503
    assert "GOOGLE_OAUTH_CLIENT_ID" in error.value.detail


def test_google_oauth_callback_rejects_state_mismatch_before_network_or_storage():
    request = SimpleNamespace(cookies={
        main.GOOGLE_OAUTH_STATE_COOKIE: "cookie-state",
        main.GOOGLE_OAUTH_VERIFIER_COOKIE: "pkce-verifier",
    })
    session = SimpleNamespace(
        get=AsyncMock(),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
        scalars=AsyncMock(),
    )
    response = asyncio.run(main.google_oauth_callback(
        request=request, code="authorization-code", state="wrong-state",
        error=None, session=session,
    ))
    assert response.status_code == 303
    assert "status=state_error" in response.headers["location"]
    session.get.assert_not_awaited()
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


def test_google_oauth_callback_encrypts_offline_grant_and_resolves_paused_runs(monkeypatch):
    monkeypatch.setattr(main.settings, "google_oauth_client_id", "google-client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", "google-secret")
    monkeypatch.setattr(
        main.settings,
        "google_oauth_redirect_uri",
        "http://localhost:8080/api/v1/auth/google/callback",
    )
    monkeypatch.setattr(main.settings, "app_env", "development")
    scopes = " ".join(main.GOOGLE_OAUTH_SCOPES)

    class FakeResponse:
        def __init__(self, payload):
            self.payload = payload
            self.status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return self.payload

    class FakeOAuthClient:
        def __init__(self, **kwargs):
            self.options = kwargs
            self.token_request = None

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def post(self, url, **kwargs):
            assert url == main.GOOGLE_TOKEN_URL
            self.token_request = kwargs["data"]
            assert self.token_request["code_verifier"] == "test-pkce-verifier"
            return FakeResponse({
                "access_token": "google-access-token",
                "refresh_token": "google-refresh-token",
                "expires_in": 3600,
                "scope": scopes,
                "token_type": "Bearer",
            })

        async def get(self, url, **kwargs):
            assert url == main.GOOGLE_USERINFO_URL
            assert kwargs["headers"]["Authorization"] == "Bearer google-access-token"
            return FakeResponse({
                "sub": "google-subject-123",
                "email": "owner@example.com",
                "email_verified": True,
            })

    notifications = [
        SimpleNamespace(run_id="run-active", status="active"),
        SimpleNamespace(run_id="run-dismissed", status="dismissed"),
    ]

    class ScalarResults:
        def all(self):
            return notifications

    session = SimpleNamespace(
        get=AsyncMock(return_value=None),
        scalars=AsyncMock(return_value=ScalarResults()),
        add=Mock(),
        commit=AsyncMock(),
        rollback=AsyncMock(),
    )
    scheduled = []
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeOAuthClient)
    monkeypatch.setattr(main, "encrypt_secret", lambda value: "encrypted-token-document")
    monkeypatch.setattr(main, "schedule_paused_run_resume", scheduled.append)

    request = SimpleNamespace(cookies={
        main.GOOGLE_OAUTH_STATE_COOKIE: "matching-state",
        main.GOOGLE_OAUTH_VERIFIER_COOKIE: "test-pkce-verifier",
    })
    response = asyncio.run(main.google_oauth_callback(
        request=request,
        code="authorization-code",
        state="matching-state",
        error=None,
        session=session,
    ))

    assert response.status_code == 303
    assert "status=connected" in response.headers["location"]
    assert len(session.add.call_args_list) == 1
    account = session.add.call_args.args[0]
    assert account.id == "google"
    assert account.account_email == "owner@example.com"
    assert "google-refresh-token" not in account.credential_encrypted
    assert set(account.granted_scopes) == set(scopes.split())
    assert all(item.status == "resolved" for item in notifications)
    assert set(scheduled) == {"run-active", "run-dismissed"}
    session.commit.assert_awaited_once()


def test_google_oauth_callback_requires_gmail_and_drive_scopes(monkeypatch):
    monkeypatch.setattr(main.settings, "google_oauth_client_id", "google-client")
    monkeypatch.setattr(main.settings, "google_oauth_client_secret", "google-secret")
    monkeypatch.setattr(
        main.settings, "google_oauth_redirect_uri",
        "http://localhost:8080/api/v1/auth/google/callback",
    )
    monkeypatch.setattr(main.settings, "app_env", "development")

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"access_token": "token", "scope": "openid email profile"}

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return FakeResponse()

    session = SimpleNamespace(
        get=AsyncMock(), add=Mock(), commit=AsyncMock(), rollback=AsyncMock()
    )
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    request = SimpleNamespace(cookies={
        main.GOOGLE_OAUTH_STATE_COOKIE: "state",
        main.GOOGLE_OAUTH_VERIFIER_COOKIE: "verifier",
    })
    response = asyncio.run(main.google_oauth_callback(
        request=request, code="code", state="state", error=None, session=session
    ))
    assert "status=scope_error" in response.headers["location"]
    session.get.assert_not_awaited()
    session.add.assert_not_called()


def test_google_oauth_status_never_returns_stored_tokens():
    account = SimpleNamespace(
        account_email="owner@example.com",
        granted_scopes=["gmail.readonly", "drive.readonly"],
        connected_at=None,
        credential_encrypted="secret-ciphertext",
    )
    session = SimpleNamespace(get=AsyncMock(return_value=account))
    result = asyncio.run(main.google_oauth_status(session))
    assert result["connected"] is True
    assert result["account_email"] == "owner@example.com"
    assert "credential_encrypted" not in result
    assert "refresh_token" not in result


def test_google_disconnect_only_reports_provider_revocation_on_http_success(monkeypatch):
    monkeypatch.setattr(
        main,
        "decrypt_secret",
        lambda value: json.dumps({"refresh_token": "google-refresh-token"}),
    )

    class FakeResponse:
        status_code = 400

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            assert url == main.GOOGLE_REVOKE_URL
            assert kwargs["data"]["token"] == "google-refresh-token"
            return FakeResponse()

    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)
    account = SimpleNamespace(credential_encrypted="encrypted-token")
    session = SimpleNamespace(
        get=AsyncMock(return_value=account),
        delete=AsyncMock(),
        commit=AsyncMock(),
    )

    response = asyncio.run(main.disconnect_google_oauth(session))
    assert response == {"disconnected": True, "provider_revoked": False}
    session.delete.assert_awaited_once_with(account)
    session.commit.assert_awaited_once()

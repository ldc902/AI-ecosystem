import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from app import google_workspace as google
from app.models import WorkspaceOAuthAccount


def _account():
    return WorkspaceOAuthAccount(
        id="google",
        provider="google",
        account_subject="subject-1",
        account_email="owner@example.com",
        granted_scopes=[
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/drive.readonly",
        ],
        credential_encrypted="ciphertext",
        token_expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )


class FakeResponse:
    def __init__(self, payload, *, content_type="application/json", status_code=200, content=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = {"content-type": content_type}
        self.content = content if content is not None else json.dumps(payload).encode("utf-8")
        self.text = self.content.decode("utf-8", errors="replace")

    def json(self):
        return self.payload


class FakeSessionClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def get(self, url, **kwargs):
        self.requests.append((url, kwargs))
        if not self.responses:
            raise AssertionError("Unexpected extra Google API request.")
        return self.responses.pop(0)


def test_cached_google_access_token_is_reused_without_refresh(monkeypatch):
    account = _account()
    monkeypatch.setattr(
        google, "decrypt_secret",
        lambda _: json.dumps({"access_token": "cached-access-token", "refresh_token": "refresh"}),
    )

    class NoNetwork:
        def __init__(self, **kwargs):
            raise AssertionError("A valid cached token must not trigger a refresh request.")

    monkeypatch.setattr(google.httpx, "AsyncClient", NoNetwork)
    token = asyncio.run(google.get_google_access_token(None, account))
    assert token == "cached-access-token"


def test_google_gmail_search_returns_metadata_without_modifying_or_downloading_messages(monkeypatch):
    account = _account()
    monkeypatch.setattr(
        google, "decrypt_secret",
        lambda _: json.dumps({"access_token": "cached-token", "refresh_token": "refresh"}),
    )
    client = FakeSessionClient([
        FakeResponse({
            "messages": [{"id": "MSG_12345", "threadId": "THREAD_1"}],
            "nextPageToken": "more",
        }),
        FakeResponse({
            "id": "MSG_12345",
            "threadId": "THREAD_1",
            "snippet": "A project approval message.",
            "internalDate": "1790000000000",
            "payload": {"headers": [
                {"name": "From", "value": "manager@example.com"},
                {"name": "Subject", "value": "Project approval"},
            ]},
        }),
    ])

    class ClientFactory:
        def __init__(self, **kwargs):
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return client

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(google.httpx, "AsyncClient", ClientFactory)
    result = asyncio.run(google.execute_google_workspace_operation(
        None, account, "search_gmail", {"query": "subject:approval", "limit": 3}
    ))

    assert result["messages"][0]["headers"]["subject"] == "Project approval"
    assert result["next_page_available"] is True
    assert result["content_is_untrusted"] is True
    assert len(client.requests) == 2
    assert client.requests[0][0] == google.GOOGLE_GMAIL_API + "/messages"
    assert client.requests[0][1]["params"]["q"] == "subject:approval"
    assert client.requests[0][1]["headers"]["Authorization"] == "Bearer cached-token"


def test_google_drive_search_is_fixed_to_google_host_and_returns_metadata(monkeypatch):
    account = _account()
    monkeypatch.setattr(
        google, "decrypt_secret",
        lambda _: json.dumps({"access_token": "cached-token", "refresh_token": "refresh"}),
    )
    client = FakeSessionClient([FakeResponse({
        "files": [{"id": "FILE_12345", "name": "Plan.docx", "mimeType": "text/plain"}],
    })])

    class ClientFactory:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return client

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(google.httpx, "AsyncClient", ClientFactory)
    result = asyncio.run(google.execute_google_workspace_operation(
        None, account, "search_drive", {"query": "name contains 'Plan'", "limit": 10}
    ))
    assert result["files"][0]["name"] == "Plan.docx"
    assert client.requests[0][0] == google.GOOGLE_DRIVE_API + "/files"
    assert client.requests[0][1]["params"]["pageSize"] == 10


def test_google_sheets_remain_metadata_only_in_the_read_only_connector(monkeypatch):
    account = _account()
    monkeypatch.setattr(
        google, "decrypt_secret",
        lambda _: json.dumps({"access_token": "cached-token", "refresh_token": "refresh"}),
    )
    client = FakeSessionClient([FakeResponse({
        "id": "FILE_12345",
        "name": "Private sheet",
        "mimeType": "application/vnd.google-apps.spreadsheet",
        "webViewLink": "https://drive.google.com/file/d/FILE_12345",
    })])

    class ClientFactory:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return client

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(google.httpx, "AsyncClient", ClientFactory)
    result = asyncio.run(google.execute_google_workspace_operation(
        None, account, "read_drive_file", {"file_id": "FILE_12345"}
    ))
    assert result["content"] is None
    assert "not previewed" in result["message"]
    assert len(client.requests) == 1


def test_google_gmail_plain_text_decoder_handles_nested_parts():
    import base64

    encoded = base64.urlsafe_b64encode(b"Approval granted").decode("ascii").rstrip("=")
    result = google._gmail_plain_text({
        "mimeType": "multipart/mixed",
        "parts": [{
            "mimeType": "multipart/alternative",
            "parts": [{"mimeType": "text/plain", "body": {"data": encoded}}],
        }],
    })
    assert result == "Approval granted"


def test_google_gmail_search_rejects_empty_query_and_excessive_limit(monkeypatch):
    account = _account()
    monkeypatch.setattr(
        google, "decrypt_secret",
        lambda _: json.dumps({"access_token": "cached-token", "refresh_token": "refresh"}),
    )

    class NoNetwork:
        def __init__(self, **kwargs):
            raise AssertionError("Invalid search input must fail before network access.")

    monkeypatch.setattr(google.httpx, "AsyncClient", NoNetwork)
    with pytest.raises(ValueError, match="query"):
        asyncio.run(google.execute_google_workspace_operation(
            None, account, "search_gmail", {"query": ""}
        ))
    with pytest.raises(ValueError, match="between"):
        asyncio.run(google.execute_google_workspace_operation(
            None, account, "search_gmail", {"query": "hello", "limit": 20}
        ))


def test_google_invalid_grant_requires_owner_reauthorization(monkeypatch):
    account = _account()
    account.token_expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    monkeypatch.setattr(
        google, "decrypt_secret",
        lambda _: json.dumps({"access_token": "expired", "refresh_token": "refresh"}),
    )
    monkeypatch.setattr(google, "_google_settings", lambda: type(
        "GoogleSettings", (), {
            "google_oauth_client_id": "client",
            "google_oauth_client_secret": "secret",
        }
    )())

    class RefreshClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, **kwargs):
            assert url == google.GOOGLE_TOKEN_URL
            return FakeResponse({"error": "invalid_grant"}, status_code=400)

    monkeypatch.setattr(google.httpx, "AsyncClient", RefreshClient)
    with pytest.raises(google.GoogleReauthorizationRequired, match="Reconnect Google"):
        asyncio.run(google.get_google_access_token(None, account))


def test_google_connector_rejects_unknown_operations_without_network():
    with pytest.raises(ValueError, match="Unsupported Google Workspace operation"):
        asyncio.run(google.execute_google_workspace_operation(
            None, _account(), "send_email", {}
        ))



def test_google_workspace_redirect_responses_are_rejected():
    class RedirectClient:
        async def get(self, url, **kwargs):
            return FakeResponse({}, status_code=302, content=b"")

    async def scenario():
        with pytest.raises(google.GoogleWorkspaceError, match="redirect"):
            await google._api_get(
                RedirectClient(),
                "https://www.googleapis.com/drive/v3/files",
                "token",
            )

    asyncio.run(scenario())


def test_google_binary_drive_files_are_not_downloaded(monkeypatch):
    account = _account()
    monkeypatch.setattr(
        google, "decrypt_secret",
        lambda _: json.dumps({"access_token": "cached-token", "refresh_token": "refresh"}),
    )
    client = FakeSessionClient([FakeResponse({
        "id": "FILE_12345",
        "name": "Archive.zip",
        "mimeType": "application/zip",
    })])

    class ClientFactory:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return client

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(google.httpx, "AsyncClient", ClientFactory)
    result = asyncio.run(google.execute_google_workspace_operation(
        None, account, "read_drive_file", {"file_id": "FILE_12345"}
    ))
    assert result["content"] is None
    assert "not downloaded" in result["message"]
    assert len(client.requests) == 1


def test_google_gmail_message_preview_skips_mime_attachments():
    import base64

    body = base64.urlsafe_b64encode(b"Visible message text").decode("ascii").rstrip("=")
    attachment = base64.urlsafe_b64encode(b"Private attachment payload").decode("ascii").rstrip("=")
    result = google._gmail_plain_text({
        "mimeType": "multipart/mixed",
        "parts": [
            {
                "mimeType": "text/plain",
                "body": {"data": body},
            },
            {
                "mimeType": "text/plain",
                "filename": "private.txt",
                "headers": [{"name": "Content-Disposition", "value": "attachment; filename=private.txt"}],
                "body": {"data": attachment},
            },
        ],
    })
    assert result == "Visible message text"
    assert "Private attachment payload" not in result

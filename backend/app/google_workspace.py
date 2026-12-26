"""Owner-authorized, read-only Google Gmail and Drive access.

Tokens are stored only as Fernet-encrypted JSON on WorkspaceOAuthAccount.
No browser cookies, API keys, or refresh tokens are ever exposed to agents.
"""
from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import WorkspaceOAuthAccount
from app.security import decrypt_secret, encrypt_secret

GOOGLE_PROVIDER = "google"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
GOOGLE_DRIVE_API = "https://www.googleapis.com/drive/v3"
GOOGLE_OAUTH_SCOPES = (
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
)
GOOGLE_DATA_SCOPES = frozenset(GOOGLE_OAUTH_SCOPES[3:])
_ACCESS_TOKEN_REFRESH_SKEW = timedelta(seconds=90)
_MAX_API_RESPONSE_BYTES = 2_000_000
_MAX_TEXT_RESULT_CHARS = 24_000
_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{5,200}$")


class GoogleWorkspaceError(RuntimeError):
    """A safe-to-report Google Workspace API failure."""


class GoogleReauthorizationRequired(GoogleWorkspaceError):
    """The stored offline grant is no longer usable and needs user consent."""


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        value = " ".join(data.split())
        if value:
            self.parts.append(value)


def _credentials(account: WorkspaceOAuthAccount) -> dict[str, Any]:
    try:
        value = json.loads(decrypt_secret(account.credential_encrypted) or "{}")
    except (ValueError, TypeError, RuntimeError) as exc:
        raise GoogleReauthorizationRequired(
            "The encrypted Google account credential could not be read. Reconnect Google."
        ) from exc
    if not isinstance(value, dict) or not value.get("refresh_token"):
        raise GoogleReauthorizationRequired(
            "The Google offline grant is unavailable. Reconnect Google to continue."
        )
    return value


def _store_credentials(account: WorkspaceOAuthAccount, value: dict[str, Any]) -> None:
    account.credential_encrypted = encrypt_secret(json.dumps(value, separators=(",", ":")))
    account.updated_at = datetime.now(timezone.utc)


def _google_settings():
    from app.config import settings
    if not settings.google_oauth_client_id or not settings.google_oauth_client_secret:
        raise GoogleWorkspaceError("Google OAuth is not configured on this server.")
    return settings


async def get_google_access_token(
    session: AsyncSession,
    account: WorkspaceOAuthAccount,
) -> str:
    """Return a usable access token, refreshing it before expiry when necessary."""
    credentials = _credentials(account)
    now = datetime.now(timezone.utc)
    expires_at = account.token_expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    access_token = str(credentials.get("access_token") or "")
    if access_token and expires_at and expires_at - now > _ACCESS_TOKEN_REFRESH_SKEW:
        return access_token

    settings = _google_settings()
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=8.0),
        follow_redirects=False,
    ) as client:
        try:
            response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.google_oauth_client_id,
                    "client_secret": settings.google_oauth_client_secret,
                    "refresh_token": credentials["refresh_token"],
                    "grant_type": "refresh_token",
                },
                headers={"Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise GoogleWorkspaceError("Google token refresh could not reach the authorization server.") from exc
    try:
        document = response.json()
    except ValueError as exc:
        raise GoogleWorkspaceError("Google returned an invalid token-refresh response.") from exc
    if response.status_code == 400 and isinstance(document, dict) and document.get("error") == "invalid_grant":
        raise GoogleReauthorizationRequired(
            "Google has revoked or expired this account's offline grant. Reconnect Google to continue."
        )
    if response.status_code >= 400:
        raise GoogleWorkspaceError(f"Google token refresh failed with HTTP {response.status_code}.")
    token = str(document.get("access_token") or "") if isinstance(document, dict) else ""
    if not token:
        raise GoogleWorkspaceError("Google token refresh returned no access token.")
    credentials["access_token"] = token
    if document.get("refresh_token"):
        credentials["refresh_token"] = document["refresh_token"]
    _store_credentials(account, credentials)
    expires_in = max(60, min(int(document.get("expires_in") or 3600), 86400))
    account.token_expires_at = now + timedelta(seconds=expires_in)
    await session.flush()
    return token


def _decode_body(data: str) -> str:
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
        return raw.decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""


def _gmail_plain_text(payload: dict[str, Any]) -> str:
    plain: list[str] = []
    html: list[str] = []

    def visit(part: dict[str, Any]) -> None:
        headers = {
            str(item.get("name") or "").lower(): str(item.get("value") or "").lower()
            for item in (part.get("headers") or [])
            if isinstance(item, dict)
        }
        if part.get("filename") or "attachment" in headers.get("content-disposition", ""):
            return
        mime = str(part.get("mimeType") or "").lower()
        body = part.get("body") or {}
        data = str(body.get("data") or "")
        if data:
            decoded = _decode_body(data)
            if mime == "text/plain":
                plain.append(decoded)
            elif mime == "text/html":
                html.append(decoded)
        for child in part.get("parts") or []:
            if isinstance(child, dict):
                visit(child)

    visit(payload)
    if plain:
        return "\n".join(plain)
    if html:
        parser = _HTMLText()
        parser.feed("\n".join(html))
        return unescape("\n".join(parser.parts))
    return ""


def _message_headers(payload: dict[str, Any]) -> dict[str, str]:
    headers = payload.get("headers") or []
    output = {}
    for item in headers:
        if isinstance(item, dict):
            name = str(item.get("name") or "").lower()
            if name in {"from", "to", "subject", "date"}:
                output[name] = str(item.get("value") or "")[:500]
    return output


def _safe_gmail_query(value: Any) -> str:
    query = str(value or "").strip()
    if not query or len(query) > 400:
        raise ValueError("Gmail search query must contain 1 to 400 characters.")
    if "\x00" in query:
        raise ValueError("Gmail search query contains an invalid character.")
    return query


def _safe_limit(value: Any, default: int = 8, maximum: int = 12) -> int:
    try:
        limit = int(value if value is not None else default)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("Result limit must be a valid integer.") from exc
    if not 1 <= limit <= maximum:
        raise ValueError(f"Result limit must be between 1 and {maximum}.")
    return limit


async def _api_get(client: httpx.AsyncClient, url: str, token: str, params=None) -> httpx.Response:
    try:
        response = await client.get(
            url,
            params=params,
            headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise GoogleWorkspaceError("Google Workspace request failed to connect.") from exc
    if response.status_code == 401:
        raise GoogleReauthorizationRequired(
            "Google rejected the stored access grant. Reconnect Google to continue."
        )
    if 300 <= response.status_code < 400:
        raise GoogleWorkspaceError("Google Workspace returned a redirect; redirects are not followed.")
    if response.status_code >= 400:
        raise GoogleWorkspaceError(f"Google Workspace API returned HTTP {response.status_code}.")
    if len(response.content) > _MAX_API_RESPONSE_BYTES:
        raise GoogleWorkspaceError("Google Workspace returned a response above the 2 MB safety limit.")
    return response


# The shared repository stores exact source bytes, so native Google documents are
# exported to portable Office formats while ordinary document files are copied
# without modification. Executables, archives and arbitrary binary formats are
# deliberately excluded from this import path.
GOOGLE_GMAIL_READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GOOGLE_DRIVE_READ_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
_GOOGLE_DRIVE_NATIVE_EXPORTS = {
    "application/vnd.google-apps.document": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".docx",
    ),
    "application/vnd.google-apps.spreadsheet": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".xlsx",
    ),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".pptx",
    ),
    "application/vnd.google-apps.drawing": ("application/pdf", ".pdf"),
}
_GOOGLE_DRIVE_DOWNLOAD_TYPES = {
    "application/pdf": ".pdf",
    "text/plain": ".txt",
    "text/markdown": ".md",
    "text/csv": ".csv",
    "application/json": ".json",
    "application/rtf": ".rtf",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}


def google_drive_import_format(mime_type: str | None) -> tuple[str, str] | None:
    """Return (download/export MIME type, safe filename extension) for importable files."""
    normalized = str(mime_type or "").split(";", 1)[0].strip().lower()
    native = _GOOGLE_DRIVE_NATIVE_EXPORTS.get(normalized)
    if native:
        return native
    extension = _GOOGLE_DRIVE_DOWNLOAD_TYPES.get(normalized)
    return (normalized, extension) if extension else None


async def download_google_drive_file(
    session: AsyncSession,
    account: WorkspaceOAuthAccount,
    file_id: str,
    *,
    max_bytes: int,
) -> dict[str, Any]:
    """Download one explicitly selected, supported Drive document for repository import.

    Google Docs, Sheets, Slides and Drawings are exported to DOCX, XLSX, PPTX
    and PDF respectively. Other supported document files are copied byte-for-byte.
    The response is bounded by the shared repository's per-file limit.
    """
    safe_file_id = str(file_id or "")
    if not _ID_PATTERN.fullmatch(safe_file_id):
        raise ValueError("A valid Google Drive file ID is required.")
    if not isinstance(max_bytes, int) or max_bytes < 1:
        raise ValueError("A positive repository file-size limit is required.")

    token = await get_google_access_token(session, account)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(25.0, connect=8.0),
        follow_redirects=False,
    ) as client:
        metadata = (await _api_get(
            client,
            GOOGLE_DRIVE_API + "/files/" + safe_file_id,
            token,
            {"fields": "id,name,mimeType,modifiedTime,webViewLink,size"},
        )).json()
        if not isinstance(metadata, dict) or str(metadata.get("id") or "") != safe_file_id:
            raise GoogleWorkspaceError("Google Drive did not return the requested file metadata.")

        file_format = google_drive_import_format(metadata.get("mimeType"))
        if file_format is None:
            raise ValueError(
                "This Drive file type cannot be imported. Supported formats include Google Docs, "
                "Sheets, Slides, Drawings, PDF, Word, Excel, PowerPoint, CSV and text files."
            )
        download_mime, extension = file_format

        raw_size = metadata.get("size")
        if raw_size not in (None, ""):
            try:
                declared_size = int(raw_size)
            except (TypeError, ValueError, OverflowError):
                declared_size = 0
            if declared_size > max_bytes:
                raise GoogleWorkspaceError(
                    f"The selected Drive file exceeds the repository per-file limit of {max_bytes} bytes."
                )

        if str(metadata.get("mimeType") or "").lower().startswith("application/vnd.google-apps."):
            url = GOOGLE_DRIVE_API + "/files/" + safe_file_id + "/export"
            params = {"mimeType": download_mime}
        else:
            url = GOOGLE_DRIVE_API + "/files/" + safe_file_id
            params = {"alt": "media"}

        response = await _api_get(client, url, token, params)
        data = bytes(response.content)
        if len(data) > max_bytes:
            raise GoogleWorkspaceError(
                f"The selected Drive file exceeds the repository per-file limit of {max_bytes} bytes."
            )

    raw_name = str(metadata.get("name") or "drive-document").replace(chr(92), "/").rsplit("/", 1)[-1]
    stem = raw_name.rsplit(".", 1)[0] if "." in raw_name else raw_name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-._")[:150] or "drive-document"
    filename = stem + extension
    return {
        "file": metadata,
        "filename": filename,
        "mime_type": download_mime,
        "content": data,
    }


async def verify_google_workspace_connection(
    session: AsyncSession,
    account: WorkspaceOAuthAccount,
    *,
    verify_gmail: bool = True,
    verify_drive: bool = True,
) -> dict[str, Any]:
    """Verify read-only Gmail and Drive API access without returning account data.

    This function may refresh the OAuth access token. It is only called from
    the owner-invoked connector verification endpoint, never from background
    readiness inventory.
    """
    if not verify_gmail and not verify_drive:
        raise ValueError("Select at least one owner-authorized Google read service.")

    previous_expiry = account.token_expires_at
    token = await get_google_access_token(session, account)
    # Persist a rotated refresh token before probing either API. A later API
    # error must not roll back a refresh-token rotation that Google accepted.
    await session.commit()

    checks: dict[str, int] = {}
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=8.0),
        follow_redirects=False,
    ) as client:
        if verify_gmail:
            gmail_response = await _api_get(
                client,
                GOOGLE_GMAIL_API + "/profile",
                token,
            )
            checks["gmail_read"] = int(gmail_response.status_code)
        if verify_drive:
            drive_response = await _api_get(
                client,
                GOOGLE_DRIVE_API + "/about",
                token,
                {"fields": "user(permissionId)"},
            )
            checks["drive_read"] = int(drive_response.status_code)

    return {
        "status": "verified",
        "checks": checks,
        "token_refreshed": account.token_expires_at != previous_expiry,
    }


async def execute_google_workspace_operation(
    session: AsyncSession,
    account: WorkspaceOAuthAccount,
    operation: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Run one explicitly selected, read-only Gmail or Drive action."""
    supported = {"search_gmail", "read_gmail_message", "search_drive", "read_drive_file"}
    if operation not in supported:
        raise ValueError("Unsupported Google Workspace operation.")

    # Validate all user-controlled arguments before refreshing credentials or
    # issuing a remote request.
    validated: dict[str, Any] = {}
    if operation == "search_gmail":
        validated["query"] = _safe_gmail_query(arguments.get("query"))
        validated["limit"] = _safe_limit(arguments.get("limit"), maximum=10)
    elif operation == "read_gmail_message":
        message_id = str(arguments.get("message_id") or "")
        if not _ID_PATTERN.fullmatch(message_id):
            raise ValueError("A valid Gmail message ID is required.")
        validated["message_id"] = message_id
    elif operation == "search_drive":
        query = str(arguments.get("query") or "").strip()
        if len(query) > 500 or "\x00" in query:
            raise ValueError("Drive search query must contain at most 500 valid characters.")
        validated["query"] = query
        validated["limit"] = _safe_limit(arguments.get("limit"), maximum=20)
    else:
        file_id = str(arguments.get("file_id") or "")
        if not _ID_PATTERN.fullmatch(file_id):
            raise ValueError("A valid Google Drive file ID is required.")
        validated["file_id"] = file_id

    token = await get_google_access_token(session, account)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(25.0, connect=8.0),
        follow_redirects=False,
    ) as client:
        if operation == "search_gmail":
            query = validated["query"]
            limit = validated["limit"]
            listing = (await _api_get(
                client,
                GOOGLE_GMAIL_API + "/messages",
                token,
                {"q": query, "maxResults": limit},
            )).json()
            messages = []
            for item in (listing.get("messages") or [])[:limit]:
                message_id = str(item.get("id") or "")
                if not _ID_PATTERN.fullmatch(message_id):
                    continue
                metadata = (await _api_get(
                    client,
                    GOOGLE_GMAIL_API + "/messages/" + message_id,
                    token,
                    {
                        "format": "metadata",
                        "metadataHeaders": ["From", "To", "Subject", "Date"],
                    },
                )).json()
                messages.append({
                    "id": message_id,
                    "thread_id": str(metadata.get("threadId") or ""),
                    "snippet": str(metadata.get("snippet") or "")[:600],
                    "headers": _message_headers(metadata.get("payload") or {}),
                    "internal_date": str(metadata.get("internalDate") or ""),
                })
            return {
                "operation": operation,
                "query": query,
                "messages": messages,
                "next_page_available": bool(listing.get("nextPageToken")),
                "scope": "Gmail read-only; no messages were sent, changed, or deleted.",
                "content_is_untrusted": True,
            }

        if operation == "read_gmail_message":
            message_id = validated["message_id"]
            document = (await _api_get(
                client,
                GOOGLE_GMAIL_API + "/messages/" + message_id,
                token,
                {"format": "full"},
            )).json()
            payload = document.get("payload") or {}
            text_body = _gmail_plain_text(payload)[:_MAX_TEXT_RESULT_CHARS]
            return {
                "operation": operation,
                "message_id": message_id,
                "thread_id": str(document.get("threadId") or ""),
                "headers": _message_headers(payload),
                "snippet": str(document.get("snippet") or "")[:1000],
                "body_text": text_body,
                "body_truncated": len(text_body) >= _MAX_TEXT_RESULT_CHARS,
                "attachments_downloaded": False,
                "scope": "Gmail read-only; attachments are not downloaded and no messages were modified.",
                "content_is_untrusted": True,
            }

        if operation == "search_drive":
            query = validated["query"]
            limit = validated["limit"]
            params = {
                "q": (query + " and " if query else "") + "trashed = false",
                "pageSize": limit,
                "orderBy": "modifiedTime desc",
                "fields": "files(id,name,mimeType,modifiedTime,webViewLink,size),nextPageToken",
            }
            document = (await _api_get(
                client, GOOGLE_DRIVE_API + "/files", token, params
            )).json()
            return {
                "operation": operation,
                "query": query,
                "files": document.get("files") or [],
                "next_page_available": bool(document.get("nextPageToken")),
                "scope": "Google Drive read-only; files were not changed or shared.",
                "content_is_untrusted": True,
            }

        file_id = validated["file_id"]
        metadata = (await _api_get(
            client,
            GOOGLE_DRIVE_API + "/files/" + file_id,
            token,
            {"fields": "id,name,mimeType,modifiedTime,webViewLink,size"},
        )).json()
        mime_type = str(metadata.get("mimeType") or "").lower()
        if (
            mime_type.startswith("application/vnd.google-apps.")
            and mime_type != "application/vnd.google-apps.document"
        ) or (
            not mime_type.startswith("text/")
            and mime_type != "application/vnd.google-apps.document"
        ):
            return {
                "operation": operation,
                "file": metadata,
                "content": None,
                "message": (
                    "This file format is not previewed and not downloaded; only Google Docs "
                    "and plain-text files are previewed."
                ),
                "content_is_untrusted": True,
            }

        url = (
            GOOGLE_DRIVE_API + "/files/" + file_id + "/export"
            if mime_type == "application/vnd.google-apps.document"
            else GOOGLE_DRIVE_API + "/files/" + file_id
        )
        response = await _api_get(
            client,
            url,
            token,
            {"mimeType": "text/plain"}
            if mime_type == "application/vnd.google-apps.document"
            else {"alt": "media"},
        )
        content_type = response.headers.get("content-type", "").lower()
        if "text/" not in content_type and "json" not in content_type:
            return {
                "operation": operation,
                "file": metadata,
                "content": None,
                "message": "The Google Drive response is not a text preview and was not returned.",
                "content_is_untrusted": True,
            }
        text_body = response.text[:_MAX_TEXT_RESULT_CHARS]
        return {
            "operation": operation,
            "file": metadata,
            "content": text_body,
            "content_truncated": len(response.content) > _MAX_TEXT_RESULT_CHARS,
            "scope": "Google Drive read-only; the file was not changed or shared.",
            "content_is_untrusted": True,
        }

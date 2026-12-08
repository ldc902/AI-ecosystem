from __future__ import annotations

import hashlib
import json
import re
from email.utils import parseaddr
from typing import Any
from urllib.parse import urlsplit

import httpx


RESEND_API_BASE_URL = "https://api.resend.com"
MAX_RESPONSE_BYTES = 1_000_000
MAX_EMAIL_BODY_LENGTH = 50_000
MAX_RECIPIENTS = 5
MAX_SUBJECT_LENGTH = 200
EMAIL_ADDRESS_PATTERN = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


def supports_resend_email(provider: Any | None) -> bool:
    """Use a saved Resend credential only against Resend's official API."""
    if provider is None or not provider.enabled or not provider.api_key:
        return False
    if str(provider.provider_type).lower() != "resend":
        return False
    base = str(provider.api_base or RESEND_API_BASE_URL).strip()
    parsed = urlsplit(base)
    try:
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and parsed.hostname == "api.resend.com"
        and port in (None, 443)
        and parsed.username is None
        and parsed.password is None
        and parsed.path.rstrip("/") in {"", "/"}
        and not parsed.query
        and not parsed.fragment
    )


def _safe_error(value: Any, api_key: str) -> str:
    message = str(value or "Resend email operation failed.")
    if api_key:
        message = message.replace(api_key, "[REDACTED]")
    message = re.sub(
        r"(?i)(?:re|rk|sk)[_-][A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}",
        "[REDACTED]",
        message,
    )
    message = re.sub(
        r"(?i)(api[_-]?key|authorization|access[_-]?token|secret|password)(\s*[:=]\s*)(?:Bearer\s+)?[^\s,;]+",
        r"\1\2[REDACTED]",
        message,
    )
    return message[:800]


def is_recipient_explicitly_authorized(recipients: list[str], explicit_user_text: str) -> bool:
    """Only allow addresses present in the original user request/configured agent query."""
    authorized_text = str(explicit_user_text or "").lower()
    return bool(recipients) and all(
        isinstance(address, str)
        and address.strip()
        and address.strip().lower() in authorized_text
        for address in recipients
    )


def _validate_recipients(value: Any) -> list[str]:
    raw = [value] if isinstance(value, str) else value
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_RECIPIENTS:
        raise ValueError(f"Provide between one and {MAX_RECIPIENTS} email recipients.")
    recipients: list[str] = []
    for item in raw:
        if not isinstance(item, str) or len(item) > 320 or any(char in item for char in "\r\n"):
            raise ValueError("Each recipient must be a valid email address.")
        _display_name, address = parseaddr(item.strip())
        if not EMAIL_ADDRESS_PATTERN.fullmatch(address):
            raise ValueError(f"Invalid email recipient: {item[:100]}")
        if address.lower() in {entry.lower() for entry in recipients}:
            continue
        recipients.append(address)
    if not recipients:
        raise ValueError("At least one valid email recipient is required.")
    return recipients


def _validate_email_content(subject: Any, text_body: Any, html_body: Any) -> tuple[str, str | None, str | None]:
    if not isinstance(subject, str):
        raise ValueError("An email subject is required.")
    clean_subject = subject.strip()
    if not clean_subject or len(clean_subject) > MAX_SUBJECT_LENGTH or any(char in clean_subject for char in "\r\n"):
        raise ValueError(f"Email subjects must be 1–{MAX_SUBJECT_LENGTH} characters and contain no line breaks.")
    if text_body is not None and not isinstance(text_body, str):
        raise ValueError("Email text content must be a string.")
    if html_body is not None and not isinstance(html_body, str):
        raise ValueError("Email HTML content must be a string.")
    clean_text = text_body.strip() if isinstance(text_body, str) else None
    clean_html = html_body.strip() if isinstance(html_body, str) else None
    if not clean_text and not clean_html:
        raise ValueError("Provide a plain-text or HTML email body.")
    if (clean_text and len(clean_text) > MAX_EMAIL_BODY_LENGTH) or (
        clean_html and len(clean_html) > MAX_EMAIL_BODY_LENGTH
    ):
        raise ValueError(f"Email content must be no longer than {MAX_EMAIL_BODY_LENGTH} characters.")
    return clean_subject, clean_text or None, clean_html or None


async def _request_json(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    api_key: str,
    payload: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "AI-Ecosystem/1.0",
    }
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key[:256]
    try:
        async with client.stream(
            method,
            f"{RESEND_API_BASE_URL}{path}",
            headers=headers,
            json=payload,
        ) as response:
            collected = bytearray()
            async for chunk in response.aiter_bytes():
                collected.extend(chunk)
                if len(collected) > MAX_RESPONSE_BYTES:
                    raise RuntimeError("Resend returned a response larger than the bounded JSON limit.")
            if response.status_code < 200 or response.status_code >= 300:
                try:
                    error_document = json.loads(bytes(collected).decode("utf-8"))
                    detail = error_document.get("message") or error_document.get("error")
                except (UnicodeDecodeError, json.JSONDecodeError, AttributeError):
                    detail = None
                raise RuntimeError(_safe_error(detail or f"Resend returned HTTP {response.status_code}.", api_key))
            content_type = response.headers.get("content-type", "").lower()
            if "json" not in content_type:
                raise RuntimeError("Resend returned an unexpected response type.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("Resend email operation timed out.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("Resend email operation could not reach the official API.") from exc

    try:
        document = json.loads(bytes(collected).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Resend returned invalid JSON.") from exc
    if not isinstance(document, dict):
        raise RuntimeError("Resend returned an unexpected JSON document.")
    return document


async def send_resend_email(
    api_key: str,
    *,
    to: Any,
    subject: Any,
    text_body: Any = None,
    html_body: Any = None,
    idempotency_key: str,
) -> dict[str, Any]:
    """Send one explicitly requested message from an account-verified Resend domain."""
    if not api_key:
        raise ValueError("The Resend provider has no API key configured.")
    recipients = _validate_recipients(to)
    clean_subject, clean_text, clean_html = _validate_email_content(subject, text_body, html_body)
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise ValueError("An idempotency key is required for email delivery.")
    stable_key = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()

    timeout = httpx.Timeout(20.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        domains_document = await _request_json(
            client,
            "GET",
            "/domains",
            api_key=api_key,
        )
        domains = domains_document.get("data")
        if not isinstance(domains, list):
            raise RuntimeError("Resend did not return a domain list; no email was sent.")
        verified_domains = sorted(
            {
                str(item.get("name") or "").strip().lower()
                for item in domains
                if isinstance(item, dict)
                and str(item.get("status") or "").lower() == "verified"
                and EMAIL_ADDRESS_PATTERN.fullmatch("agent@" + str(item.get("name") or "").strip().lower())
            }
        )
        if not verified_domains:
            raise RuntimeError(
                "The configured Resend account has no verified sender domain. No email was sent."
            )

        sender_domain = verified_domains[0]
        payload: dict[str, Any] = {
            "from": f"AI Ecosystem <agents@{sender_domain}>",
            "to": recipients,
            "subject": clean_subject,
        }
        if clean_text:
            payload["text"] = clean_text
        if clean_html:
            payload["html"] = clean_html

        sent = await _request_json(
            client,
            "POST",
            "/emails",
            api_key=api_key,
            payload=payload,
            idempotency_key=stable_key,
        )
    email_id = str(sent.get("id") or "").strip()
    if not email_id:
        raise RuntimeError("Resend accepted the request without returning an email ID; delivery could not be confirmed.")
    return {
        "status": "accepted",
        "id": email_id[:180],
        "from": payload["from"],
        "to": recipients,
        "subject": clean_subject,
        "provider": "Resend",
        "message": "Resend accepted the email request and returned a message ID.",
    }

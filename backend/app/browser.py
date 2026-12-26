from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from app.config import settings


MAX_BROWSER_URL_BYTES = 2048
MAX_BROWSER_TEXT_CHARS = 30_000
MAX_BROWSER_LINKS = 30
MAX_BROWSER_RESULT_BYTES = 180_000
MAX_BROWSER_JOB_BYTES = 8_000
MAX_BROWSER_STEPS = 6
MAX_BROWSER_STEP_LABEL_CHARS = 160
MAX_BROWSER_STEP_VALUE_CHARS = 500
MAX_BROWSER_CONTROLS = 20
ALLOWED_BROWSER_STATUSES = {"passed", "failed", "rejected", "timed_out"}
_BROWSER_STEP_KEYS = {
    "click_link": {"action", "text"},
    "click_button": {"action", "text"},
    "fill_field": {"action", "label", "value"},
    "scroll": {"action", "direction", "pages"},
    "wait": {"action", "milliseconds"},
}


def validate_browser_steps(value: object) -> list[dict]:
    """Validate bounded browser interactions that cannot submit forms."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_BROWSER_STEPS:
        raise ValueError(f"Browser steps must be a list of at most {MAX_BROWSER_STEPS} actions.")
    result: list[dict] = []
    for index, raw in enumerate(value):
        if not isinstance(raw, dict):
            raise ValueError(f"Browser step {index + 1} must be an object.")
        action = str(raw.get("action") or "").strip().casefold()
        expected = _BROWSER_STEP_KEYS.get(action)
        if expected is None or set(raw) != expected:
            raise ValueError(f"Browser step {index + 1} has an unsupported action or fields.")
        if action == "click_link":
            label = " ".join(str(raw.get("text") or "").split())
            if not label or len(label) > MAX_BROWSER_STEP_LABEL_CHARS:
                raise ValueError("Link text must contain 1 to 160 characters.")
            result.append({"action": action, "text": label})
        elif action == "click_button":
            label = " ".join(str(raw.get("text") or "").split())
            if not label or len(label) > MAX_BROWSER_STEP_LABEL_CHARS:
                raise ValueError("Button text must contain 1 to 160 characters.")
            result.append({"action": action, "text": label})
        elif action == "fill_field":
            label = " ".join(str(raw.get("label") or "").split())
            field_value = raw.get("value")
            if not label or len(label) > MAX_BROWSER_STEP_LABEL_CHARS:
                raise ValueError("Field label must contain 1 to 160 characters.")
            if not isinstance(field_value, str) or len(field_value) > MAX_BROWSER_STEP_VALUE_CHARS:
                raise ValueError("Field values must be text no longer than 500 characters.")
            if chr(0) in field_value:
                raise ValueError("Browser field values cannot contain NUL characters.")
            result.append({"action": action, "label": label, "value": field_value})
        elif action == "scroll":
            direction = str(raw.get("direction") or "").strip().casefold()
            pages = raw.get("pages")
            if direction not in {"up", "down"} or type(pages) is not int or not 1 <= pages <= 3:
                raise ValueError("Scroll steps require direction up/down and 1 to 3 pages.")
            result.append({"action": action, "direction": direction, "pages": pages})
        else:
            milliseconds = raw.get("milliseconds")
            if type(milliseconds) is not int or not 100 <= milliseconds <= 1500:
                raise ValueError("Wait steps must be between 100 and 1500 milliseconds.")
            result.append({"action": action, "milliseconds": milliseconds})
    return result


def _parse_browser_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("A public HTTPS URL is required.")
    raw = value.strip()
    if len(raw.encode("utf-8")) > MAX_BROWSER_URL_BYTES:
        raise ValueError("Browser URLs are limited to 2 KB.")
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("The browser URL is malformed.") from exc
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Only public HTTPS URLs can be opened.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing embedded credentials are not allowed.")
    if port not in (None, 443):
        raise ValueError("Only the standard HTTPS port (443) is allowed.")
    host = parsed.hostname.rstrip(".").lower()
    if (
        not host
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
        or "%" in host
    ):
        raise ValueError("Local and special-use hostnames are not allowed.")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("The browser URL contains an invalid hostname.") from exc
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or any(not label or len(label) > 63 for label in host.split(".")):
            raise ValueError("The browser URL contains an invalid hostname.")
    else:
        if not address.is_global:
            raise ValueError("Private, loopback, and reserved IP addresses are not allowed.")
    authority = f"[{host}]" if ":" in host else host
    return urlunsplit(("https", authority, parsed.path or "/", parsed.query, ""))


async def validate_public_https_url(value: object) -> str:
    """Validate syntax and require every resolved address to be globally routable."""
    url = _parse_browser_url(value)
    host = urlsplit(url).hostname
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        try:
            records = await asyncio.wait_for(
                asyncio.to_thread(
                    socket.getaddrinfo,
                    host,
                    443,
                    0,
                    socket.SOCK_STREAM,
                ),
                timeout=3,
            )
        except (OSError, asyncio.TimeoutError) as exc:
            raise ValueError("The public hostname could not be resolved safely.") from exc
        resolved = {
            ipaddress.ip_address(record[4][0].split("%", 1)[0])
            for record in records
            if record and len(record) > 4 and record[4]
        }
        if not resolved or any(not item.is_global for item in resolved):
            raise ValueError("The hostname resolves to a private or non-public network address.")
    else:
        if not address.is_global:
            raise ValueError("Private, loopback, and reserved IP addresses are not allowed.")
    return url


def browser_audit_url(value: object) -> str:
    """Keep host/path for audit while dropping query strings and fragments."""
    try:
        parsed = urlsplit(_parse_browser_url(value))
    except ValueError:
        return "invalid-url"
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path[:500], "", ""))


def browser_operation_matches_task(query: str) -> bool:
    """Require a task that explicitly needs public website/page inspection."""
    task = " ".join(str(query or "").lower().split())
    if not task:
        return False
    if any(
        marker in task
        for marker in (
            "don't browse", "do not browse", "never browse", "without browsing",
            "don't open the website", "do not open the website",
            "do not visit the site", "don't visit the site",
        )
    ):
        return False
    if task.startswith((
        "explain ", "describe ", "teach ", "what is ", "why does ",
        "how does ", "how do i ", "how to ",
    )):
        return False
    action = (
        "browse", "open", "visit", "inspect", "read", "review", "navigate",
        "look at", "fetch", "load", "click", "scroll", "fill", "interact",
        "use the browser", "use a browser", "use computer",
    )
    target = (
        "website", "web site", "webpage", "web page", "url", "site",
        "documentation", "docs", "article", "online page", "public page", "browser",
        "computer", "interface", "field", "form",
    )
    return any(item in task for item in action) and any(item in task for item in target)


async def open_public_browser_page(
    url: str,
    *,
    timeout_seconds: int | None = None,
    max_text_chars: int | None = None,
    steps: object = None,
) -> dict:
    """Inspect public pages and perform bounded, non-submitting UI steps."""
    if not settings.browser_enabled:
        raise RuntimeError("The isolated public browser is disabled.")
    safe_url = await validate_public_https_url(url)
    try:
        requested_timeout = int(timeout_seconds or settings.browser_timeout_seconds)
        requested_text = int(max_text_chars or MAX_BROWSER_TEXT_CHARS)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Browser limits must be integers.") from exc
    timeout = max(5, min(requested_timeout, int(settings.browser_timeout_seconds or 25), 25))
    text_limit = max(1_000, min(requested_text, MAX_BROWSER_TEXT_CHARS))
    safe_steps = validate_browser_steps(steps)

    root = Path(settings.browser_jobs_path).resolve()
    inbox = root / "inbox"
    outbox = root / "outbox"
    if not inbox.is_dir() or not outbox.is_dir():
        raise RuntimeError("The isolated browser worker is not mounted or available.")

    job_id = str(uuid4())
    payload = {
        "id": job_id,
        "action": "open_public_page",
        "url": safe_url,
        "timeout_seconds": timeout,
        "max_text_chars": text_limit,
        "steps": safe_steps,
    }
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_BROWSER_JOB_BYTES:
        raise ValueError("Browser request exceeds the supported size limit.")

    request_path = inbox / f"{job_id}.json"
    temporary = inbox / f".{job_id}.tmp"
    result_path = outbox / f"{job_id}.json"
    try:
        temporary.write_bytes(encoded)
        temporary.chmod(0o660)
        temporary.replace(request_path)
    except OSError as exc:
        for candidate in (temporary, request_path):
            try:
                candidate.unlink()
            except OSError:
                pass
        raise RuntimeError("Could not submit the public page to the isolated browser.") from exc

    deadline = time.monotonic() + timeout + 12
    try:
        while time.monotonic() < deadline:
            if result_path.is_file():
                if result_path.stat().st_size > MAX_BROWSER_RESULT_BYTES:
                    raise RuntimeError("The browser worker returned an oversized result.")
                try:
                    result = json.loads(result_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as exc:
                    raise RuntimeError("The browser worker returned an invalid result.") from exc
                if (
                    not isinstance(result, dict)
                    or result.get("job_id") != job_id
                    or result.get("action") != "open_public_page"
                ):
                    raise RuntimeError("Browser result metadata did not match the submitted job.")
                if result.get("status") not in ALLOWED_BROWSER_STATUSES:
                    raise RuntimeError("The browser worker returned an unsupported status.")
                for field, limit in (("title", 500), ("text", text_limit)):
                    value = result.get(field, "")
                    if not isinstance(value, str) or len(value) > limit:
                        raise RuntimeError(f"The browser worker returned invalid {field} data.")
                if result.get("status") == "passed":
                    result["final_url"] = await validate_public_https_url(result.get("final_url"))
                links = result.get("links", [])
                if not isinstance(links, list) or len(links) > MAX_BROWSER_LINKS:
                    raise RuntimeError("The browser worker returned an invalid link list.")
                safe_links = []
                for link in links:
                    if not isinstance(link, dict):
                        continue
                    label = link.get("text", "")
                    href = link.get("url", "")
                    if not isinstance(label, str) or len(label) > 240:
                        continue
                    try:
                        validated_href = await validate_public_https_url(href)
                    except ValueError:
                        continue
                    safe_links.append({"text": label, "url": validated_href})
                result["links"] = safe_links
                raw_steps = result.get("steps", [])
                if not isinstance(raw_steps, list) or len(raw_steps) > MAX_BROWSER_STEPS:
                    raise RuntimeError("The browser worker returned an invalid action history.")
                result["steps"] = [
                    {
                        "action": str(item.get("action") or "")[:32],
                        "status": str(item.get("status") or "")[:24],
                        "detail": " ".join(str(item.get("detail") or "").split())[:240],
                    }
                    for item in raw_steps if isinstance(item, dict)
                ]
                raw_controls = result.get("controls", [])
                if not isinstance(raw_controls, list) or len(raw_controls) > MAX_BROWSER_CONTROLS:
                    raise RuntimeError("The browser worker returned an invalid control list.")
                result["controls"] = [
                    {
                        "label": " ".join(str(item.get("label") or "").split())[:MAX_BROWSER_STEP_LABEL_CHARS],
                        "type": str(item.get("type") or "")[:32],
                        "tag": str(item.get("tag") or "")[:16],
                        "placeholder": " ".join(str(item.get("placeholder") or "").split())[:160],
                    }
                    for item in raw_controls if isinstance(item, dict)
                    and str(item.get("label") or "").strip()
                ]
                return result
            await asyncio.sleep(0.2)
        raise TimeoutError("The public browser did not return before the job deadline.")
    finally:
        for candidate in (request_path, result_path, temporary):
            try:
                candidate.unlink()
            except OSError:
                pass

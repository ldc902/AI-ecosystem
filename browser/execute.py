from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import sys
import time
from urllib.parse import urlsplit, urlunsplit

MAX_JOB_BYTES = 8_000
MAX_TEXT_CHARS = 30_000
MAX_LINKS = 30
MAX_RESULT_BYTES = 180_000


def _parse_public_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.encode("utf-8")) > 2048:
        raise ValueError("A valid public HTTPS URL is required.")
    try:
        parsed = urlsplit(value.strip())
        port = parsed.port
    except ValueError as exc:
        raise ValueError("The URL is malformed.") from exc
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("Only public HTTPS URLs can be opened.")
    if parsed.username is not None or parsed.password is not None or port not in (None, 443):
        raise ValueError("Embedded credentials and non-standard ports are not allowed.")
    host = parsed.hostname.rstrip(".").lower()
    if (
        not host or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
        or "%" in host
    ):
        raise ValueError("Local and special-use hostnames are not allowed.")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("The URL hostname is invalid.") from exc
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or any(not label or len(label) > 63 for label in host.split(".")):
            raise ValueError("The URL hostname is invalid.")
    else:
        if not address.is_global:
            raise ValueError("Private and reserved IP addresses are not allowed.")
    authority = f"[{host}]" if ":" in host else host
    return urlunsplit(("https", authority, parsed.path or "/", parsed.query, ""))


async def validate_public_url(value: object) -> str:
    # The browser container has no direct egress. The dedicated CONNECT proxy
    # performs DNS validation and pins the TCP connection to a public IP.
    return _parse_public_url(value)


async def _render(job: dict) -> dict:
    from playwright.async_api import async_playwright

    url = await validate_public_url(job.get("url"))
    timeout = max(5, min(int(job.get("timeout_seconds") or 20), 25))
    max_text = max(1_000, min(int(job.get("max_text_chars") or MAX_TEXT_CHARS), MAX_TEXT_CHARS))
    started = time.monotonic()
    request_count = 0
    request_limit = 80
    dns_semaphore = asyncio.Semaphore(12)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True,
            proxy={"server": "http://browser-proxy:3128"},
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--disable-background-networking",
                "--disable-default-apps",
                "--disable-extensions",
                "--disable-sync",
                "--no-first-run",
                "--no-default-browser-check",
            ],
        )
        try:
            context = await browser.new_context(
                accept_downloads=False,
                service_workers="block",
                ignore_https_errors=False,
                java_script_enabled=True,
                permissions=[],
                viewport={"width": 1280, "height": 900},
            )

            async def guard_request(route):
                nonlocal request_count
                request_count += 1
                request = route.request
                if request_count > request_limit or request.method not in {"GET", "HEAD"}:
                    await route.abort("blockedbyclient")
                    return
                if request.resource_type in {"media", "object", "websocket", "eventsource"}:
                    await route.abort("blockedbyclient")
                    return
                try:
                    async with dns_semaphore:
                        await validate_public_url(request.url)
                except (ValueError, TypeError):
                    await route.abort("blockedbyclient")
                    return
                await route.continue_()

            await context.route("**/*", guard_request)
            async def block_websocket(route):
                await route.close(code=1008, reason="WebSocket access is disabled.")
            await context.route_web_socket("**/*", block_websocket)
            page = await context.new_page()
            response = await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=timeout * 1000,
            )
            try:
                await page.wait_for_load_state("networkidle", timeout=2_500)
            except Exception:
                # Dynamic pages often keep analytics connections open; DOM readiness is enough.
                pass
            title = (await page.title())[:500]
            body = page.locator("body")
            text = ""
            if await body.count():
                text = await body.evaluate(
                    "(element, limit) => (element.innerText || '').slice(0, limit)",
                    max_text,
                )
            text = str(text or "").strip()[:max_text]
            raw_links = await page.locator("a[href]").evaluate_all(
                """nodes => nodes.slice(0, 120).map(node => ({
                    text: (node.innerText || node.getAttribute('aria-label') || '').trim().slice(0, 240),
                    url: node.href
                }))"""
            )
            links = []
            for item in raw_links:
                if len(links) >= MAX_LINKS:
                    break
                label = str(item.get("text") or "").strip()
                href = item.get("url")
                if not href:
                    continue
                try:
                    async with dns_semaphore:
                        safe_href = await validate_public_url(href)
                except (ValueError, TypeError):
                    continue
                links.append({"text": label, "url": safe_href})
            final_url = await validate_public_url(page.url)
            return {
                "status": "passed",
                "title": title,
                "final_url": final_url,
                "http_status": response.status if response is not None else None,
                "text": text,
                "links": links,
                "duration_ms": int((time.monotonic() - started) * 1000),
            }
        finally:
            await browser.close()


async def main() -> None:
    raw = sys.stdin.buffer.read(MAX_JOB_BYTES + 1)
    job_id = ""
    try:
        if len(raw) > MAX_JOB_BYTES:
            raise ValueError("Browser job exceeded the request size limit.")
        job = json.loads(raw.decode("utf-8"))
        if (
            not isinstance(job, dict)
            or set(job) != {"id", "action", "url", "timeout_seconds", "max_text_chars"}
            or job.get("action") != "open_public_page"
        ):
            raise ValueError("Unsupported browser job.")
        job_id = str(job.get("id") or "")
        import uuid
        uuid.UUID(job_id)
        result = await _render(job)
    except asyncio.TimeoutError:
        result = {"status": "timed_out", "title": "", "final_url": "", "text": "", "links": []}
    except Exception as exc:
        result = {
            "status": "rejected" if isinstance(exc, (ValueError, TypeError)) else "failed",
            "title": "",
            "final_url": "",
            "text": "",
            "links": [],
            "error": str(exc)[:500],
        }
    result["job_id"] = job_id
    result["action"] = "open_public_page"
    output = json.dumps(result, ensure_ascii=False).encode("utf-8")
    if len(output) > MAX_RESULT_BYTES:
        output = json.dumps({
            "status": "failed",
            "title": "",
            "final_url": "",
            "text": "",
            "links": [],
            "error": "Browser result exceeded the output size limit.",
            "job_id": job_id,
            "action": "open_public_page",
        }).encode("utf-8")
    sys.stdout.buffer.write(output)


if __name__ == "__main__":
    asyncio.run(main())

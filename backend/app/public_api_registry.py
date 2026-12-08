from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.tooling import _assert_safe_destination, fetch_openapi_document, validate_openapi_spec


APIS_GURU_INDEX_URL = "https://api.apis.guru/v2/list.json"
MAX_DIRECTORY_BYTES = 28_000_000
MAX_DIRECTORY_CANDIDATES = 8
DIRECTORY_CACHE_SECONDS = 3600
_DIRECTORY_CACHE: dict[str, Any] | None = None
_DIRECTORY_CACHE_AT = 0.0
_DIRECTORY_CACHE_LOCK = asyncio.Lock()
SUPPORTED_METHODS = {"get", "post", "put", "patch", "delete"}
SENSITIVE_PARAMETER_NAMES = re.compile(
    r"(?:^|[_-])(api[_-]?key|key|auth|authorization|token|auth[_-]?token|access[_-]?token|client[_-]?secret|password|secret)(?:$|[_-])",
    re.IGNORECASE,
)
QUERY_STOP_WORDS = {
    "api", "apis", "service", "services", "public", "openapi", "rest",
    "integration", "connect", "tool", "tools", "for", "the", "and", "with",
}


def _query_terms(query: str) -> list[str]:
    cleaned = " ".join(str(query or "").lower().split())
    terms = [
        term for term in re.findall(r"[a-z0-9][a-z0-9.-]{1,}", cleaned)
        if term not in QUERY_STOP_WORDS
    ]
    return terms[:12]


async def _download_api_directory() -> dict[str, Any]:
    timeout = httpx.Timeout(25.0, connect=8.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            async with client.stream(
                "GET",
                APIS_GURU_INDEX_URL,
                headers={"Accept": "application/json"},
            ) as response:
                if response.status_code != 200:
                    raise RuntimeError(f"Public API catalogue returned HTTP {response.status_code}.")
                content_type = response.headers.get("content-type", "").lower()
                if "json" not in content_type:
                    raise RuntimeError("Public API catalogue returned an unexpected response type.")
                collected = bytearray()
                async for chunk in response.aiter_bytes():
                    collected.extend(chunk)
                    if len(collected) > MAX_DIRECTORY_BYTES:
                        raise RuntimeError("Public API catalogue exceeded its bounded download size.")
    except httpx.TimeoutException as exc:
        raise RuntimeError("Public API catalogue search timed out.") from exc
    except httpx.HTTPError as exc:
        raise RuntimeError("Public API catalogue could not be reached.") from exc

    try:
        directory = json.loads(bytes(collected).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeError("Public API catalogue returned invalid JSON.") from exc
    if not isinstance(directory, dict):
        raise RuntimeError("Public API catalogue returned an unexpected document.")
    return directory


async def _load_api_directory() -> dict[str, Any]:
    global _DIRECTORY_CACHE, _DIRECTORY_CACHE_AT
    now = time.monotonic()
    if _DIRECTORY_CACHE is not None and now - _DIRECTORY_CACHE_AT < DIRECTORY_CACHE_SECONDS:
        return _DIRECTORY_CACHE
    async with _DIRECTORY_CACHE_LOCK:
        now = time.monotonic()
        if _DIRECTORY_CACHE is not None and now - _DIRECTORY_CACHE_AT < DIRECTORY_CACHE_SECONDS:
            return _DIRECTORY_CACHE
        directory = await _download_api_directory()
        _DIRECTORY_CACHE = directory
        _DIRECTORY_CACHE_AT = time.monotonic()
        return directory


async def search_public_apis(query: str, limit: int = 6) -> list[dict[str, Any]]:
    """Search the open APIs.guru OpenAPI directory without requiring an API key."""
    terms = _query_terms(query)
    if not terms:
        raise ValueError("Provide a specific API capability or service name to search for.")
    safe_limit = max(1, min(int(limit), MAX_DIRECTORY_CANDIDATES))
    directory = await _load_api_directory()

    candidates: list[tuple[int, dict[str, Any]]] = []
    for provider, services in directory.items():
        if not isinstance(provider, str) or not isinstance(services, dict):
            continue
        for service, entry in services.items():
            if not isinstance(service, str) or not isinstance(entry, dict):
                continue
            versions = entry.get("versions")
            if not isinstance(versions, dict) or not versions:
                continue
            preferred = str(entry.get("preferred") or "")
            version = preferred if preferred in versions else sorted(versions)[-1]
            version_entry = versions.get(version)
            if not isinstance(version_entry, dict):
                continue
            info = version_entry.get("info") if isinstance(version_entry.get("info"), dict) else {}
            title = str(info.get("title") or entry.get("apiName") or service)
            description = str(info.get("description") or "")
            text = " ".join((provider, service, title, description)).lower()
            matched = [term for term in terms if term in text]
            if not matched:
                continue
            score = len(matched) * 3
            if " ".join(terms) in text:
                score += 12
            if provider.lower() in terms:
                score += 5
            if service.lower() in terms:
                score += 5
            spec_url = str(version_entry.get("swaggerUrl") or "")
            if not spec_url:
                continue
            parsed = urlsplit(spec_url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                continue
            candidates.append((score, {
                "id": f"{provider}/{service}/{version}",
                "provider": provider,
                "service": service,
                "version": version,
                "title": title[:180],
                "description": description[:700],
                "spec_url": spec_url,
            }))

    candidates.sort(key=lambda item: (-item[0], item[1]["title"].lower(), item[1]["id"]))
    return [candidate for _, candidate in candidates[:safe_limit]]


def _has_auth_parameter(parameters: Any) -> bool:
    if not isinstance(parameters, list):
        return False
    for parameter in parameters:
        if not isinstance(parameter, dict):
            continue
        name = str(parameter.get("name") or "").strip()
        location = str(parameter.get("in") or "").lower()
        if location in {"header", "query", "cookie"} and SENSITIVE_PARAMETER_NAMES.search(name):
            return True
    return False


async def resolve_public_api_spec(candidate: dict[str, Any]) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    """Fetch a catalogue entry, rejecting auth-only operations and unsafe API hosts."""
    spec_url = str(candidate.get("spec_url") or "")
    spec = await fetch_openapi_document(spec_url, allow_private_network=False)
    if not str(spec.get("openapi") or "").startswith("3."):
        raise ValueError("Only OpenAPI 3.x API documents can be connected automatically.")

    servers = spec.get("servers")
    if not isinstance(servers, list) or not servers:
        raise ValueError("The API specification does not publish an explicit HTTPS server URL.")
    server_url = str((servers[0] or {}).get("url") or "").strip()
    if not server_url or "{" in server_url or "}" in server_url:
        raise ValueError("The API server URL is missing or requires an unresolved tenant variable.")
    parsed_server = urlsplit(server_url)
    try:
        server_port = parsed_server.port
    except ValueError as exc:
        raise ValueError("The API server URL contains an invalid port.") from exc
    if (
        parsed_server.scheme != "https"
        or not parsed_server.hostname
        or parsed_server.username
        or parsed_server.password
        or parsed_server.query
        or parsed_server.fragment
        or server_port not in (None, 443)
    ):
        raise ValueError("Automatically connected APIs must use a clean public HTTPS server URL.")
    await _assert_safe_destination(server_url, allow_private_network=False)

    global_security = spec.get("security") or []
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        raise ValueError("The OpenAPI document has no API paths.")

    safe_paths: dict[str, Any] = {}
    for path, path_item in paths.items():
        if not isinstance(path, str) or not path.startswith("/") or not isinstance(path_item, dict):
            continue
        if _has_auth_parameter(path_item.get("parameters")):
            continue
        safe_item: dict[str, Any] = {}
        if "parameters" in path_item:
            safe_item["parameters"] = path_item["parameters"]
        for method, operation in path_item.items():
            if method.lower() not in SUPPORTED_METHODS or not isinstance(operation, dict):
                continue
            operation_security = operation.get("security", global_security)
            if operation_security:
                continue
            if _has_auth_parameter(operation.get("parameters")):
                continue
            safe_item[method] = operation
        if any(method.lower() in SUPPORTED_METHODS for method in safe_item):
            safe_paths[path] = safe_item
        if sum(
            1
            for item in safe_paths.values()
            for key in item
            if key.lower() in SUPPORTED_METHODS
        ) >= 200:
            break

    if not safe_paths:
        raise ValueError("This API requires credentials for its available operations; no unauthenticated endpoints were found.")

    filtered_spec = dict(spec)
    filtered_spec["paths"] = safe_paths
    operations = validate_openapi_spec(filtered_spec)
    if not operations:
        raise ValueError("No supported unauthenticated API operations were found.")
    return server_url.rstrip("/"), filtered_spec, operations

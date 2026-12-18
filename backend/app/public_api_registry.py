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

MAX_API_SEARCH_TERMS = 6
API_SEARCH_SYNONYMS = {
    "affiliate": ("commission", "commerce"),
    "affiliates": ("commission", "commerce"),
    "marketing": ("advertising", "campaign", "social"),
    "advertising": ("ads", "campaign", "marketing"),
    "ecommerce": ("e-commerce", "storefront", "commerce"),
    "e-commerce": ("ecommerce", "storefront", "commerce"),
    "storefront": ("ecommerce", "shop", "commerce"),
    "commerce": ("ecommerce", "storefront", "checkout"),
    "sales": ("crm", "checkout", "commerce"),
    "crm": ("sales", "customer", "commerce"),
    "image": ("media", "design", "image-generation"),
    "video": ("media", "animation", "film"),
    "animation": ("video", "media", "design"),
    "finance": ("financial", "market-data", "investing"),
    "financial": ("finance", "market-data", "economic-data"),
    "investment": ("finance", "market-data", "stocks"),
    "git": ("github", "gitlab", "source-control"),
    "code": ("coding", "development", "repository"),
    "repository": ("git", "github", "gitlab"),
    "browser": ("web", "search", "scraping"),
    "email": ("mail", "messaging", "newsletter"),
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
    search_terms = terms[:4]
    synonym_lists = [API_SEARCH_SYNONYMS.get(term, ()) for term in terms[:4]]
    for synonym_index in range(max((len(items) for items in synonym_lists), default=0)):
        for synonyms in synonym_lists:
            if synonym_index >= len(synonyms):
                continue
            synonym = synonyms[synonym_index]
            if synonym not in search_terms:
                search_terms.append(synonym)
            if len(search_terms) >= MAX_API_SEARCH_TERMS:
                break
        if len(search_terms) >= MAX_API_SEARCH_TERMS:
            break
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
            matched = [term for term in search_terms if term in text]
            if not matched:
                continue
            score = len(matched) * 3
            if " ".join(search_terms[: len(terms[:4])]) in text:
                score += 12
            if provider.lower() in search_terms:
                score += 5
            if service.lower() in search_terms:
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


def _resolve_local_reference(reference: str, spec: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve only local JSON Pointer refs; never fetch external references."""
    if not reference.startswith("#/"):
        return None
    value: Any = spec
    try:
        for raw_part in reference[2:].split("/"):
            part = raw_part.replace("~1", "/").replace("~0", "~")
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
    except (TypeError, KeyError):
        return None
    return value if isinstance(value, dict) else None


def _resolve_parameter_list(parameters: Any, spec: dict[str, Any]) -> list[dict[str, Any]] | None:
    if parameters is None:
        return []
    if not isinstance(parameters, list):
        return None
    resolved: list[dict[str, Any]] = []
    for parameter in parameters:
        if not isinstance(parameter, dict):
            return None
        if "$ref" in parameter:
            target = _resolve_local_reference(str(parameter.get("$ref") or ""), spec)
            if target is None or not str(parameter.get("$ref") or "").startswith("#/components/parameters/"):
                return None
            resolved.append(target)
        else:
            resolved.append(parameter)
    return resolved


def _has_auth_parameter(parameters: Any) -> bool:
    if not isinstance(parameters, list):
        return True
    for parameter in parameters:
        if not isinstance(parameter, dict):
            return True
        name = str(parameter.get("name") or "").strip()
        location = str(parameter.get("in") or "").lower()
        if location in {"header", "query", "cookie"} and SENSITIVE_PARAMETER_NAMES.search(name):
            return True
    return False


def _schema_has_credential_property(
    schema: Any,
    spec: dict[str, Any],
    depth: int = 0,
) -> bool:
    if depth > 12 or not isinstance(schema, dict):
        return False
    if "$ref" in schema:
        reference = str(schema.get("$ref") or "")
        resolved = _resolve_local_reference(reference, spec)
        if resolved is None or not reference.startswith("#/components/schemas/"):
            return True
        schema = resolved

    properties = schema.get("properties")
    if isinstance(properties, dict):
        for name, child in properties.items():
            if SENSITIVE_PARAMETER_NAMES.search(str(name)):
                return True
            if _schema_has_credential_property(child, spec, depth + 1):
                return True
    for field in ("items", "additionalProperties"):
        child = schema.get(field)
        if isinstance(child, dict) and _schema_has_credential_property(child, spec, depth + 1):
            return True
    for field in ("allOf", "oneOf", "anyOf"):
        children = schema.get(field)
        if isinstance(children, list) and any(
            _schema_has_credential_property(child, spec, depth + 1)
            for child in children
        ):
            return True
    return False


def _request_body_has_credential_property(
    request_body: Any,
    spec: dict[str, Any],
) -> bool:
    if request_body is None:
        return False
    if not isinstance(request_body, dict):
        return True
    if "$ref" in request_body:
        reference = str(request_body.get("$ref") or "")
        resolved = _resolve_local_reference(reference, spec)
        if resolved is None or not reference.startswith("#/components/requestBodies/"):
            return True
        request_body = resolved
    body_content = request_body.get("content") or {}
    if not isinstance(body_content, dict):
        return True
    for media_type, media in body_content.items():
        if "json" not in str(media_type).lower() or not isinstance(media, dict):
            continue
        schema = media.get("schema") or {}
        if isinstance(schema, dict) and "$ref" in schema:
            reference = str(schema.get("$ref") or "")
            schema = _resolve_local_reference(reference, spec)
            if schema is None:
                return True
        if _schema_has_credential_property(schema, spec):
            return True
    return False


async def resolve_public_api_spec(candidate: dict[str, Any]) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    """Fetch a catalogue entry, rejecting auth-only operations and unsafe API hosts."""
    spec_url = str(candidate.get("spec_url") or "")
    spec = await fetch_openapi_document(spec_url, allow_private_network=False)
    if not str(spec.get("openapi") or "").startswith("3."):
        raise ValueError("Only OpenAPI 3.x API documents can be connected automatically.")

    servers = spec.get("servers")
    if not isinstance(servers, list) or not servers or not isinstance(servers[0], dict):
        raise ValueError("The API specification does not publish an explicit HTTPS server URL.")
    server_url = str(servers[0].get("url") or "").strip()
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
        path_parameters = _resolve_parameter_list(path_item.get("parameters"), spec)
        if path_parameters is None or _has_auth_parameter(path_parameters):
            continue
        safe_item: dict[str, Any] = {}
        if path_parameters:
            safe_item["parameters"] = path_parameters
        for method, operation in path_item.items():
            if method.lower() not in SUPPORTED_METHODS or not isinstance(operation, dict):
                continue
            operation_security = operation.get("security", global_security)
            if operation_security:
                continue
            operation_parameters = _resolve_parameter_list(operation.get("parameters"), spec)
            if (
                operation_parameters is None
                or _has_auth_parameter(operation_parameters)
                or _request_body_has_credential_property(operation.get("requestBody"), spec)
            ):
                continue
            safe_operation = dict(operation)
            if operation_parameters:
                safe_operation["parameters"] = operation_parameters
            elif "parameters" in safe_operation:
                safe_operation["parameters"] = []
            safe_item[method] = safe_operation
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

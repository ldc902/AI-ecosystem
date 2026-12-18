import base64
import json
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from app.tooling import MAX_RESPONSE_BYTES, _assert_safe_destination, _redact_payload


MCP_REGISTRY_BASE = "https://registry.modelcontextprotocol.io"
MCP_MODERN_PROTOCOL = "2026-07-28"
MCP_LEGACY_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")
MAX_REGISTRY_RESULTS = 10
MAX_MCP_TOOLS = 40
MAX_MCP_TOOL_SCHEMA_BYTES = 12_000
MAX_MCP_RESPONSE_BYTES = 32_000_000
MAX_MCP_MEDIA_BYTES = 24_000_000
MCP_SEARCH_TERM_LIMIT = 6
MCP_SEARCH_SYNONYMS = {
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
    "git": ("github", "gitlab", "source-control"),
    "code": ("coding", "development", "repository"),
    "repository": ("git", "github", "gitlab"),
    "image": ("media", "design", "image-generation"),
    "video": ("media", "animation", "film"),
    "animation": ("video", "media", "design"),
    "finance": ("financial", "market-data", "investing"),
    "financial": ("finance", "market-data", "economic-data"),
    "investment": ("finance", "market-data", "stocks"),
    "browser": ("web", "search", "scraping"),
    "email": ("mail", "messaging", "newsletter"),
}


class MCPProtocolError(ValueError):
    def __init__(self, message: str, status_code: int | None = None, rpc_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.rpc_code = rpc_code


def _clean_server_record(record: dict[str, Any]) -> dict[str, Any] | None:
    server = record.get("server") if isinstance(record.get("server"), dict) else record
    meta = record.get("_meta") if isinstance(record.get("_meta"), dict) else {}
    official = meta.get("io.modelcontextprotocol.registry/official")
    official = official if isinstance(official, dict) else {}

    remotes = server.get("remotes") if isinstance(server.get("remotes"), list) else []
    streamable = next(
        (
            remote for remote in remotes
            if isinstance(remote, dict) and remote.get("type") == "streamable-http"
        ),
        None,
    )
    if not isinstance(streamable, dict) or not isinstance(streamable.get("url"), str):
        return None

    name = str(server.get("name") or "").strip()
    if not name or len(name) > 200:
        return None
    version = str(server.get("version") or "").strip()
    endpoint = streamable["url"].strip()
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None

    return {
        "name": name,
        "title": str(server.get("title") or name)[:160],
        "description": str(server.get("description") or "")[:700],
        "version": version[:80],
        "endpoint": endpoint[:2000],
        "headers": streamable.get("headers") if isinstance(streamable.get("headers"), list) else [],
        "variables": streamable.get("variables") if isinstance(streamable.get("variables"), dict) else {},
        "repository_url": str((server.get("repository") or {}).get("url") or "")[:1000]
        if isinstance(server.get("repository"), dict) else "",
        "website_url": str(server.get("websiteUrl") or "")[:1000],
        "registry_status": str(official.get("status") or "unknown"),
        "is_latest": bool(official.get("isLatest", True)),
    }


async def _registry_get(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    url = MCP_REGISTRY_BASE.rstrip("/") + "/" + path.lstrip("/")
    await _assert_safe_destination(url, False)
    timeout = httpx.Timeout(15.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        async with client.stream("GET", url, params=params, headers={"Accept": "application/json"}) as response:
            if response.status_code != 200:
                raise ValueError(f"MCP Registry returned HTTP {response.status_code}.")
            collected = bytearray()
            async for chunk in response.aiter_bytes():
                collected.extend(chunk)
                if len(collected) > 2_000_000:
                    raise ValueError("MCP Registry response exceeded the 2 MB limit.")
    try:
        payload = json.loads(bytes(collected))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("MCP Registry returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("MCP Registry returned an unexpected response.")
    return payload


async def search_mcp_registry(query: str, limit: int = MAX_REGISTRY_RESULTS) -> list[dict[str, Any]]:
    """Search the official Registry using one or more useful capability terms."""
    normalized = " ".join(str(query or "").split())[:120]
    if len(normalized) < 3:
        raise ValueError("MCP discovery searches must contain at least three characters.")

    stop_words = {
        "create", "make", "build", "develop", "generate", "produce", "send",
        "write", "upload", "publish", "deploy", "update", "edit", "delete",
        "remove", "submit", "share", "schedule", "book", "purchase", "buy",
        "transfer", "commit", "add", "set", "post", "run", "execute",
        "use", "with", "from", "for", "the", "and", "that", "this",
        "service", "services", "tool", "tools", "plugin", "plugins",
        "server", "servers", "api", "apis", "mcp", "integration",
    }
    terms = []
    for token in re.split(r"[\s,;/]+", normalized.lower()):
        token = token.strip("._-")
        if len(token) >= 3 and token not in stop_words and token not in terms:
            terms.append(token)
    search_terms = (terms or [normalized])[:4]
    # Search aliases as well as the user's exact words. Registry matching is
    # name-oriented, so domain vocabulary helps locate providers whose product
    # names differ from the capability language in a task.
    synonym_lists = [MCP_SEARCH_SYNONYMS.get(term, ()) for term in terms[:4]]
    for synonym_index in range(max((len(items) for items in synonym_lists), default=0)):
        for synonyms in synonym_lists:
            if synonym_index >= len(synonyms):
                continue
            synonym = synonyms[synonym_index]
            if synonym not in search_terms:
                search_terms.append(synonym)
            if len(search_terms) >= MCP_SEARCH_TERM_LIMIT:
                break
        if len(search_terms) >= MCP_SEARCH_TERM_LIMIT:
            break
    bounded_limit = max(1, min(limit, MAX_REGISTRY_RESULTS))

    found: dict[str, dict[str, Any]] = {}
    for term in search_terms:
        payload = await _registry_get(
            "/v0.1/servers",
            {"search": term, "version": "latest", "limit": bounded_limit},
        )
        entries = payload.get("servers") if isinstance(payload.get("servers"), list) else []
        for record in entries:
            if not isinstance(record, dict):
                continue
            item = _clean_server_record(record)
            if item is None or item["registry_status"] != "active" or not item["is_latest"]:
                continue
            found[item["name"]] = item

    def relevance(item: dict[str, Any]) -> tuple[int, int, str]:
        searchable = item["name"].lower() + " " + item["title"].lower()
        matches = sum(1 for term in search_terms if term in searchable)
        return (-matches, len(item["name"]), item["name"])

    return sorted(found.values(), key=relevance)[:bounded_limit]

async def get_mcp_registry_server(server_name: str) -> dict[str, Any]:
    """Fetch one exact server name at its latest published version."""
    cleaned = str(server_name or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._/-]{3,200}", cleaned):
        raise ValueError("Invalid MCP Registry server name.")
    payload = await _registry_get(
        f"/v0.1/servers/{quote(cleaned, safe='')}/versions/latest"
    )
    item = _clean_server_record(payload)
    if item is None:
        raise ValueError("This MCP Registry entry does not expose a supported remote Streamable HTTP endpoint.")
    if item["name"] != cleaned:
        raise ValueError("MCP Registry returned a different server identity.")
    if item["registry_status"] != "active" or not item["is_latest"]:
        raise ValueError("This MCP server is not an active latest release.")
    return item


def resolve_remote_configuration(
    server: dict[str, Any],
    provided_headers: dict[str, str] | None = None,
    allow_missing_secrets: bool = False,
    provided_variables: dict[str, str] | None = None,
) -> tuple[str, dict[str, str]]:
    """Resolve a public endpoint, keeping supplied secrets separate from registry defaults."""
    supplied = {
        str(name).strip(): str(value)
        for name, value in (provided_headers or {}).items()
        if str(name).strip() and value is not None
    }
    endpoint = str(server.get("endpoint") or "")
    variables = server.get("variables") or {}
    supplied_variables = {
        str(name).strip(): str(value)
        for name, value in (provided_variables or {}).items()
        if str(name).strip() and value is not None
    }
    declared_variables = {str(name) for name in variables}
    if set(supplied_variables).difference(declared_variables):
        raise ValueError("MCP connection contains an undeclared endpoint variable.")
    for name, definition in variables.items():
        definition = definition if isinstance(definition, dict) else {}
        if definition.get("isSecret"):
            raise ValueError(
                f"MCP Registry endpoint variable '{name}' is marked secret; secret values are not permitted in endpoint URLs."
            )
        value = supplied_variables.get(str(name), definition.get("default"))
        if value is None or str(value) == "":
            if definition.get("isRequired"):
                raise ValueError(
                    f"MCP server requires a tenant or endpoint value for '{name}'. Provide this value in the connection settings."
                )
            value = ""
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(name)):
            raise ValueError("MCP server has an invalid endpoint template variable.")
        endpoint = endpoint.replace("{" + str(name) + "}", quote(str(value), safe="-._~"))

    if "{" in endpoint or "}" in endpoint:
        raise ValueError("MCP server endpoint contains an unresolved template variable.")
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("MCP server endpoint must be a clean public HTTPS URL.")

    declared_headers = {
        str(item.get("name") or "").strip()
        for item in (server.get("headers") or [])
        if isinstance(item, dict)
    }
    if set(supplied).difference(declared_headers):
        raise ValueError("MCP connection contains an undeclared HTTP header.")
    headers: dict[str, str] = {}
    reserved = {
        "accept", "content-type", "content-length", "host",
        "mcp-protocol-version", "mcp-method", "mcp-name", "mcp-session-id",
    }
    for item in server.get("headers") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", name) or name.lower() in reserved or name.lower().startswith("mcp-"):
            raise ValueError("MCP server declares an invalid or reserved HTTP header name.")
        default_value = item.get("default")
        secret = bool(item.get("isSecret"))
        value = supplied.get(name, default_value)
        if secret:
            supplied_value = supplied.get(name)
            if supplied_value is not None:
                headers[name] = supplied_value[:4096]
                continue
            if item.get("isRequired") and allow_missing_secrets:
                continue
            if item.get("isRequired"):
                raise ValueError(
                    f"MCP server requires a secret credential named '{name}'. The agent cannot invent account credentials."
                )
            continue
        if value is None or str(value) == "":
            if item.get("isRequired"):
                raise ValueError(
                    f"MCP server requires a required header named '{name}'. Provide this value in the connection settings."
                )
            continue
        headers[name] = str(value)[:4096]
    return endpoint, headers


def _read_json_rpc_response(response: httpx.Response, request_id: int | str | None) -> dict[str, Any] | None:
    if response.status_code == 202 or not response.content:
        return None
    if len(response.content) > MAX_MCP_RESPONSE_BYTES:
        raise ValueError("MCP server response exceeded the 32 MB limit.")

    content_type = response.headers.get("content-type", "").lower()
    raw = response.text
    payloads: list[dict[str, Any]] = []
    if "text/event-stream" in content_type:
        for line in raw.splitlines():
            if line.startswith("data:"):
                value = line[5:].strip()
                if value and value != "[DONE]":
                    try:
                        item = json.loads(value)
                        if isinstance(item, dict):
                            payloads.append(item)
                    except json.JSONDecodeError:
                        continue
    else:
        try:
            item = response.json()
            if isinstance(item, list):
                payloads.extend(value for value in item if isinstance(value, dict))
            elif isinstance(item, dict):
                payloads.append(item)
        except ValueError as exc:
            raise MCPProtocolError("MCP server returned invalid JSON.", response.status_code) from exc

    matches = [
        item for item in payloads
        if request_id is None or item.get("id") == request_id
    ]
    message = matches[-1] if matches else (payloads[-1] if payloads else None)
    if message is None:
        if response.status_code < 200 or response.status_code >= 300:
            raise MCPProtocolError(
                f"MCP server returned HTTP {response.status_code}.",
                response.status_code,
            )
        return None
    if isinstance(message.get("error"), dict):
        error = message["error"]
        raise MCPProtocolError(
            "MCP JSON-RPC error: " + str(error.get("message") or "remote error")[:400],
            response.status_code,
            int(error.get("code")) if isinstance(error.get("code"), int) else None,
        )
    if response.status_code < 200 or response.status_code >= 300:
        raise MCPProtocolError(
            f"MCP server returned HTTP {response.status_code}.",
            response.status_code,
        )
    return message


def _modern_meta() -> dict[str, Any]:
    return {
        "io.modelcontextprotocol/protocolVersion": MCP_MODERN_PROTOCOL,
        "io.modelcontextprotocol/clientInfo": {
            "name": "ai-ecosystem",
            "version": "0.2.0",
        },
        "io.modelcontextprotocol/clientCapabilities": {},
    }


def _encode_mcp_header_value(value: str) -> str:
    if (
        not value.isascii()
        or any(ord(char) < 0x20 or ord(char) > 0x7E for char in value)
        or value != value.strip()
        or (value.startswith("=?base64?") and value.endswith("?="))
    ):
        return "=?base64?" + base64.b64encode(value.encode("utf-8")).decode("ascii") + "?="
    return value


def _schema_header_parameters(schema: dict[str, Any]) -> list[dict[str, Any]]:
    """Collect valid x-mcp-header annotations along object property paths."""
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(current: dict[str, Any], prefix: tuple[str, ...]) -> None:
        properties = current.get("properties")
        if not isinstance(properties, dict):
            return
        for property_name, property_schema in properties.items():
            if not isinstance(property_schema, dict):
                continue
            path = prefix + (str(property_name),)
            header_name = property_schema.get("x-mcp-header")
            if header_name is not None:
                header_name = str(header_name)
                if (
                    not re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}", header_name)
                    or header_name.lower() in seen
                    or property_schema.get("type") not in {"string", "integer", "boolean"}
                ):
                    raise ValueError("MCP tool has an invalid x-mcp-header parameter definition.")
                seen.add(header_name.lower())
                collected.append({"name": header_name, "path": list(path), "type": property_schema["type"]})
            if property_schema.get("type") == "object":
                walk(property_schema, path)
            elif any(
                key in property_schema
                for key in ("items", "$ref", "oneOf", "anyOf", "allOf", "not", "if", "then", "else")
            ) and "x-mcp-header" in json.dumps(property_schema):
                raise ValueError("MCP tool places x-mcp-header outside a supported object property path.")

    walk(schema, ())
    return collected


def _mcp_parameter_headers(
    schema: dict[str, Any] | None,
    arguments: dict[str, Any],
) -> dict[str, str]:
    if not isinstance(schema, dict):
        return {}
    result: dict[str, str] = {}
    for item in _schema_header_parameters(schema):
        value: Any = arguments
        for key in item["path"]:
            if not isinstance(value, dict) or key not in value:
                value = None
                break
            value = value[key]
        if value is None:
            continue
        if item["type"] == "boolean":
            if not isinstance(value, bool):
                raise ValueError(f"MCP header parameter '{item['path'][-1]}' must be boolean.")
            encoded = "true" if value else "false"
        elif item["type"] == "integer":
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError(f"MCP header parameter '{item['path'][-1]}' must be an integer.")
            encoded = str(value)
        else:
            if not isinstance(value, str):
                raise ValueError(f"MCP header parameter '{item['path'][-1]}' must be a string.")
            encoded = value
        result["Mcp-Param-" + item["name"]] = _encode_mcp_header_value(encoded)
    return result


async def _modern_post(
    client: httpx.AsyncClient,
    endpoint: str,
    method: str,
    request_id: int,
    params: dict[str, Any] | None,
    headers: dict[str, str],
    name: str | None = None,
    schema: dict[str, Any] | None = None,
    arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    modern_params = dict(params or {})
    modern_params["_meta"] = _modern_meta()
    request_headers = {
        **headers,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": MCP_MODERN_PROTOCOL,
        "Mcp-Method": method,
    }
    if name is not None:
        request_headers["Mcp-Name"] = _encode_mcp_header_value(name)
    if schema is not None and arguments is not None:
        request_headers.update(_mcp_parameter_headers(schema, arguments))

    payload = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": method,
        "params": modern_params,
    }
    response = await client.post(endpoint, json=payload, headers=request_headers)
    message = _read_json_rpc_response(response, request_id)
    if message is None:
        raise MCPProtocolError(
            f"MCP server returned no response for {method} (HTTP {response.status_code}).",
            response.status_code,
        )
    return message


def _tools_from_list_result(result: dict[str, Any]) -> list[dict[str, Any]]:
    tool_items = result.get("tools")
    if not isinstance(tool_items, list):
        raise ValueError("MCP server did not return a tools list.")
    tools: list[dict[str, Any]] = []
    for item in tool_items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        schema = item.get("inputSchema")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name):
            continue
        if not isinstance(schema, dict) or schema.get("type") != "object":
            schema = {"type": "object", "properties": {}, "additionalProperties": True}
        if len(json.dumps(schema, ensure_ascii=True)) > MAX_MCP_TOOL_SCHEMA_BYTES:
            continue
        try:
            header_parameters = _schema_header_parameters(schema)
        except ValueError:
            continue
        tools.append({
            "name": name,
            "description": str(item.get("description") or name)[:1200],
            "input_schema": schema,
            "header_parameters": header_parameters,
            "annotations": item.get("annotations") if isinstance(item.get("annotations"), dict) else {},
        })
        if len(tools) >= MAX_MCP_TOOLS:
            break
    return tools


async def _legacy_initialize_and_list(
    client: httpx.AsyncClient,
    endpoint: str,
    headers: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    last_error: Exception | None = None
    for protocol_version in MCP_LEGACY_PROTOCOLS:
        try:
            initialized, session_id = await _mcp_legacy_post(
                client,
                endpoint,
                "initialize",
                1,
                {
                    "protocolVersion": protocol_version,
                    "capabilities": {},
                    "clientInfo": {"name": "ai-ecosystem", "version": "0.2.0"},
                },
                protocol_version,
                headers,
            )
            if not initialized or not isinstance(initialized.get("result"), dict):
                raise ValueError("MCP server did not complete protocol initialization.")
            negotiated = str(initialized["result"].get("protocolVersion") or protocol_version)
            if negotiated not in MCP_LEGACY_PROTOCOLS:
                raise ValueError("MCP server negotiated an unsupported legacy protocol version.")
            if negotiated != "2026-07-28":
                try:
                    await _mcp_legacy_post(
                        client,
                        endpoint,
                        "notifications/initialized",
                        None,
                        None,
                        negotiated,
                        headers,
                        session_id,
                    )
                except ValueError:
                    pass

            listed, session_id = await _mcp_legacy_post(
                client,
                endpoint,
                "tools/list",
                2,
                {},
                negotiated,
                headers,
                session_id,
            )
            result = listed.get("result") if isinstance(listed, dict) else None
            if not isinstance(result, dict):
                raise ValueError("MCP server returned no tools/list result.")
            tools = _tools_from_list_result(result)
            if not tools:
                raise ValueError("MCP server connected but did not expose any supported tools.")
            return tools, {
                "protocol_version": negotiated,
                "headers": headers,
                "server_instructions": str(initialized["result"].get("instructions") or "")[:2000],
            }
        except Exception as exc:
            last_error = exc
            message = str(exc).lower()
            if "protocol" not in message and "unsupported" not in message:
                break
    raise ValueError(str(last_error or "Could not initialize legacy MCP server.")[:600])


async def _mcp_legacy_post(
    client: httpx.AsyncClient,
    endpoint: str,
    method: str,
    request_id: int | None,
    params: dict[str, Any] | None,
    protocol_version: str,
    headers: dict[str, str],
    session_id: str | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        payload["id"] = request_id
    if params is not None:
        payload["params"] = params
    request_headers = {
        **headers,
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": protocol_version,
    }
    if session_id:
        request_headers["Mcp-Session-Id"] = session_id
    response = await client.post(endpoint, json=payload, headers=request_headers)
    next_session = response.headers.get("Mcp-Session-Id") or session_id
    message = _read_json_rpc_response(response, request_id)
    if message and isinstance(message.get("error"), dict):
        error = message["error"]
        raise MCPProtocolError(
            "MCP " + str(method) + " failed: " + str(error.get("message") or "remote JSON-RPC error")[:400],
            response.status_code,
            int(error.get("code")) if isinstance(error.get("code"), int) else None,
        )
    if response.status_code < 200 or response.status_code >= 300:
        raise MCPProtocolError(f"MCP server returned HTTP {response.status_code}.", response.status_code)
    return message, next_session


async def initialize_mcp_server(
    endpoint: str,
    headers: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Discover a modern stateless MCP server or fall back to the legacy handshake era."""
    await _assert_safe_destination(endpoint, False)
    safe_headers = dict(headers or {})
    timeout = httpx.Timeout(20.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        try:
            discovery = await _modern_post(
                client,
                endpoint,
                "server/discover",
                1,
                {},
                safe_headers,
            )
            discover_result = discovery.get("result")
            supported = (
                discover_result.get("supportedVersions")
                if isinstance(discover_result, dict) else None
            )
            if isinstance(supported, list) and MCP_MODERN_PROTOCOL in supported:
                listed = await _modern_post(
                    client,
                    endpoint,
                    "tools/list",
                    2,
                    {},
                    safe_headers,
                )
                list_result = listed.get("result")
                if not isinstance(list_result, dict):
                    raise ValueError("Modern MCP server returned no tools/list result.")
                tools = _tools_from_list_result(list_result)
                if not tools:
                    raise ValueError("MCP server connected but did not expose any supported tools.")
                return tools, {
                    "protocol_version": MCP_MODERN_PROTOCOL,
                    "headers": safe_headers,
                    "server_instructions": str(discover_result.get("instructions") or "")[:2000],
                }
            if isinstance(supported, list) and not any(
                version in supported for version in MCP_LEGACY_PROTOCOLS
            ):
                raise ValueError("MCP server advertises no supported modern or legacy protocol version.")
        except MCPProtocolError as exc:
            # A missing server/discover method is the normal signal from a
            # pre-2026 server. Authentication and other 5xx failures are not.
            if exc.status_code in {401, 403} or (
                exc.status_code is not None and exc.status_code >= 500
            ):
                raise
            if exc.rpc_code not in {-32601, -32600, None} and exc.status_code not in {400, 404, 405}:
                raise
        except (httpx.TimeoutException, httpx.NetworkError):
            raise
        except ValueError as exc:
            message = str(exc).lower()
            if "unsupported" not in message and "method not found" not in message and "http 404" not in message:
                raise

        return await _legacy_initialize_and_list(client, endpoint, safe_headers)


def _redact_mcp_result(result: dict[str, Any]) -> dict[str, Any]:
    """Redact text but preserve bounded image/video/audio payloads for workspace storage."""
    safe: dict[str, Any] = {}
    for key, value in result.items():
        if key != "content":
            safe[key] = (
                "[REDACTED]"
                if re.search(r"(?i)(api[_-]?key|access[_-]?token|secret|password|authorization)", str(key))
                else _redact_payload(value)
            )
            continue
        if not isinstance(value, list):
            safe[key] = _redact_payload(value)
            continue
        blocks = []
        for item in value[:80]:
            if not isinstance(item, dict):
                blocks.append(_redact_payload(item))
                continue
            block_type = str(item.get("type") or "")
            mime_type = str(item.get("mimeType") or item.get("mime_type") or "").lower()
            if block_type in {"image", "audio", "video"} and (
                mime_type.startswith("image/")
                or mime_type.startswith("video/")
                or mime_type.startswith("audio/")
            ):
                data = item.get("data")
                if isinstance(data, str) and len(data) <= MAX_MCP_RESPONSE_BYTES:
                    block = _redact_payload({key: value for key, value in item.items() if key != "data"})
                    block["data"] = data
                    blocks.append(block)
                    continue
            if block_type in {"resource", "embeddedResource"}:
                resource = item.get("resource")
                if isinstance(resource, dict):
                    resource_mime = str(resource.get("mimeType") or "").lower()
                    binary = resource.get("blob") or resource.get("data")
                    if (
                        resource_mime.startswith(("image/", "video/", "audio/"))
                        and isinstance(binary, str)
                        and len(binary) <= MAX_MCP_RESPONSE_BYTES
                    ):
                        block = _redact_payload({key: value for key, value in item.items() if key != "resource"})
                        clean_resource = _redact_payload({
                            key: value for key, value in resource.items()
                            if key not in {"blob", "data"}
                        })
                        clean_resource["blob"] = binary
                        block["resource"] = clean_resource
                        blocks.append(block)
                        continue
            blocks.append(_redact_payload(item))
        safe["content"] = blocks
    return safe


async def call_mcp_tool(
    endpoint: str,
    tool_name: str,
    arguments: dict[str, Any],
    headers: dict[str, str] | None = None,
    protocol_version: str = MCP_MODERN_PROTOCOL,
    input_schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one tool call using the stored protocol era."""
    if not isinstance(arguments, dict):
        raise ValueError("MCP tool arguments must be a JSON object.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", str(tool_name)):
        raise ValueError("Invalid MCP tool name.")
    await _assert_safe_destination(endpoint, False)
    safe_headers = dict(headers or {})
    timeout = httpx.Timeout(30.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        if protocol_version == MCP_MODERN_PROTOCOL:
            response = await _modern_post(
                client,
                endpoint,
                "tools/call",
                1,
                {"name": tool_name, "arguments": arguments},
                safe_headers,
                name=tool_name,
                schema=input_schema,
                arguments=arguments,
            )
        else:
            negotiated: str | None = None
            response: dict[str, Any] | None = None
            last_error: Exception | None = None
            for candidate in MCP_LEGACY_PROTOCOLS:
                try:
                    initialized, session_id = await _mcp_legacy_post(
                        client,
                        endpoint,
                        "initialize",
                        11,
                        {
                            "protocolVersion": candidate,
                            "capabilities": {},
                            "clientInfo": {"name": "ai-ecosystem", "version": "0.2.0"},
                        },
                        candidate,
                        safe_headers,
                    )
                    if not initialized or not isinstance(initialized.get("result"), dict):
                        raise ValueError("MCP server did not complete protocol initialization.")
                    negotiated = str(initialized["result"].get("protocolVersion") or candidate)
                    if negotiated not in MCP_LEGACY_PROTOCOLS:
                        raise ValueError("MCP server negotiated an unsupported legacy version.")
                    try:
                        await _mcp_legacy_post(
                            client,
                            endpoint,
                            "notifications/initialized",
                            None,
                            None,
                            negotiated,
                            safe_headers,
                            session_id,
                        )
                    except ValueError:
                        pass
                    response, _ = await _mcp_legacy_post(
                        client,
                        endpoint,
                        "tools/call",
                        12,
                        {"name": tool_name, "arguments": arguments},
                        negotiated,
                        safe_headers,
                        session_id,
                    )
                    break
                except Exception as exc:
                    last_error = exc
                    message = str(exc).lower()
                    if "protocol" not in message and "unsupported" not in message:
                        break
            if response is None:
                raise ValueError(str(last_error or "MCP tool call failed.")[:600])
            response = response

    result = response.get("result") if isinstance(response, dict) else None
    if not isinstance(result, dict):
        raise ValueError("MCP server returned no tool result.")
    if (
        result.get("resultType") == "input_required"
        or result.get("inputRequests")
        or "requestState" in result
    ):
        raise ValueError(
            "MCP server requested a multi-round-trip input before completing this tool call. "
            "The agent will not invent user consent, account credentials, or missing personal data."
        )
    safe_result = _redact_mcp_result(result)
    return safe_result if isinstance(safe_result, dict) else {"content": safe_result}

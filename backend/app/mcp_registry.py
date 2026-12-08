import json
import re
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from app.tooling import MAX_RESPONSE_BYTES, _assert_safe_destination, _redact_payload


MCP_REGISTRY_BASE = "https://registry.modelcontextprotocol.io"
MCP_PROTOCOL_VERSIONS = ("2025-11-25", "2026-07-28")
MAX_REGISTRY_RESULTS = 10
MAX_MCP_TOOLS = 40
MAX_MCP_TOOL_SCHEMA_BYTES = 12_000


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
        response = await client.get(url, params=params, headers={"Accept": "application/json"})
    if response.status_code != 200:
        raise ValueError(f"MCP Registry returned HTTP {response.status_code}.")
    if len(response.content) > 2_000_000:
        raise ValueError("MCP Registry response exceeded the 2 MB limit.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ValueError("MCP Registry returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("MCP Registry returned an unexpected response.")
    return payload


async def search_mcp_registry(query: str, limit: int = MAX_REGISTRY_RESULTS) -> list[dict[str, Any]]:
    """Search the official public MCP Registry by server-name substring."""
    normalized = " ".join(str(query or "").split())[:120]
    if len(normalized) < 3:
        raise ValueError("MCP discovery searches must contain at least three characters.")
    payload = await _registry_get(
        "/v0.1/servers",
        {"search": normalized, "version": "latest", "limit": max(1, min(limit, MAX_REGISTRY_RESULTS))},
    )
    entries = payload.get("servers") if isinstance(payload.get("servers"), list) else []
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for record in entries:
        if not isinstance(record, dict):
            continue
        item = _clean_server_record(record)
        if item is None or item["name"] in seen:
            continue
        if item["registry_status"] not in {"active", "unknown"} or not item["is_latest"]:
            continue
        seen.add(item["name"])
        results.append(item)
        if len(results) >= limit:
            break
    return results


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


def resolve_remote_configuration(server: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """Resolve only public endpoints and non-secret defaults; never invent credentials."""
    endpoint = str(server.get("endpoint") or "")
    variables = server.get("variables") or {}
    for name, definition in variables.items():
        definition = definition if isinstance(definition, dict) else {}
        value = definition.get("default")
        if value is None:
            if definition.get("isRequired"):
                raise ValueError(
                    f"MCP server requires a tenant or endpoint value for '{name}'. No user configuration is available."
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

    headers: dict[str, str] = {}
    for item in server.get("headers") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = item.get("default")
        secret = bool(item.get("isSecret"))
        if value is None:
            if item.get("isRequired"):
                kind = "secret credential" if secret else "required header"
                raise ValueError(
                    f"MCP server requires a {kind} named '{name}'. The agent cannot invent account credentials."
                )
            continue
        if secret:
            raise ValueError(f"MCP server header '{name}' is marked secret and has no approved credential source.")
        if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", name):
            raise ValueError("MCP server declares an invalid HTTP header name.")
        headers[name] = str(value)[:1000]

    return endpoint, headers


def _read_json_rpc_response(response: httpx.Response, request_id: int | None) -> dict[str, Any] | None:
    if response.status_code == 202 or not response.content:
        return None
    if response.status_code < 200 or response.status_code >= 300:
        if response.status_code in {401, 403}:
            raise ValueError("MCP server requires authentication or rejected unauthenticated access.")
        raise ValueError(f"MCP server returned HTTP {response.status_code}.")
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise ValueError("MCP server response exceeded the 48 KB limit.")

    content_type = response.headers.get("content-type", "").lower()
    raw = response.text
    if "text/event-stream" in content_type:
        messages = []
        for line in raw.splitlines():
            if line.startswith("data:"):
                value = line[5:].strip()
                if value and value != "[DONE]":
                    try:
                        messages.append(json.loads(value))
                    except json.JSONDecodeError:
                        continue
        for message in reversed(messages):
            if not isinstance(message, dict):
                continue
            if request_id is None or message.get("id") == request_id:
                return message
        return messages[-1] if messages else None

    try:
        payload = response.json()
    except ValueError as exc:
        raise ValueError("MCP server returned an invalid JSON-RPC response.") from exc
    if isinstance(payload, list):
        matches = [
            item for item in payload
            if isinstance(item, dict) and (request_id is None or item.get("id") == request_id)
        ]
        return matches[-1] if matches else None
    return payload if isinstance(payload, dict) else None


async def _mcp_post(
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
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": protocol_version,
        **headers,
    }
    if session_id:
        request_headers["Mcp-Session-Id"] = session_id
    response = await client.post(endpoint, json=payload, headers=request_headers)
    next_session = response.headers.get("Mcp-Session-Id") or session_id
    message = _read_json_rpc_response(response, request_id)
    if message and isinstance(message.get("error"), dict):
        error = message["error"]
        raise ValueError(
            "MCP " + str(method) + " failed: " + str(error.get("message") or "remote JSON-RPC error")[:400]
        )
    return message, next_session


async def initialize_mcp_server(
    endpoint: str,
    headers: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Initialize a remote Streamable HTTP MCP server and read its tools."""
    await _assert_safe_destination(endpoint, False)
    safe_headers = dict(headers or {})
    timeout = httpx.Timeout(20.0, connect=8.0)
    last_error: Exception | None = None
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        for protocol_version in MCP_PROTOCOL_VERSIONS:
            try:
                initialized, session_id = await _mcp_post(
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
                    safe_headers,
                )
                if not initialized or not isinstance(initialized.get("result"), dict):
                    raise ValueError("MCP server did not complete protocol initialization.")
                negotiated = str(initialized["result"].get("protocolVersion") or protocol_version)
                if negotiated not in MCP_PROTOCOL_VERSIONS:
                    negotiated = protocol_version
                if negotiated != "2026-07-28":
                    try:
                        await _mcp_post(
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
                        # Some servers implement stateless Streamable HTTP and omit the notification.
                        pass
                listed, session_id = await _mcp_post(
                    client,
                    endpoint,
                    "tools/list",
                    2,
                    {"cursor": None},
                    negotiated,
                    safe_headers,
                    session_id,
                )
                result = listed.get("result") if isinstance(listed, dict) else None
                tool_items = result.get("tools") if isinstance(result, dict) else None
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
                    tools.append({
                        "name": name,
                        "description": str(item.get("description") or name)[:1200],
                        "input_schema": schema,
                        "annotations": item.get("annotations") if isinstance(item.get("annotations"), dict) else {},
                    })
                    if len(tools) >= MAX_MCP_TOOLS:
                        break
                if not tools:
                    raise ValueError("MCP server connected but did not expose any supported tools.")
                remote_config = {
                    "protocol_version": negotiated,
                    "session_id": session_id,
                    "headers": safe_headers,
                }
                return tools, remote_config
            except Exception as exc:
                last_error = exc
                message = str(exc).lower()
                if "protocol" not in message and "unsupported" not in message:
                    break
    raise ValueError(str(last_error or "Could not initialize MCP server.")[:600])


async def call_mcp_tool(
    endpoint: str,
    tool_name: str,
    arguments: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Open a fresh bounded MCP session and execute one tool call."""
    if not isinstance(arguments, dict):
        raise ValueError("MCP tool arguments must be a JSON object.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", str(tool_name)):
        raise ValueError("Invalid MCP tool name.")
    await _assert_safe_destination(endpoint, False)
    safe_headers = dict(headers or {})
    timeout = httpx.Timeout(30.0, connect=8.0)
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        last_error: Exception | None = None
        for protocol_version in MCP_PROTOCOL_VERSIONS:
            try:
                initialized, session_id = await _mcp_post(
                    client,
                    endpoint,
                    "initialize",
                    11,
                    {
                        "protocolVersion": protocol_version,
                        "capabilities": {},
                        "clientInfo": {"name": "ai-ecosystem", "version": "0.2.0"},
                    },
                    protocol_version,
                    safe_headers,
                )
                if not initialized or not isinstance(initialized.get("result"), dict):
                    raise ValueError("MCP server did not complete protocol initialization.")
                negotiated = str(initialized["result"].get("protocolVersion") or protocol_version)
                if negotiated not in MCP_PROTOCOL_VERSIONS:
                    negotiated = protocol_version
                if negotiated != "2026-07-28":
                    try:
                        await _mcp_post(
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
                response, _ = await _mcp_post(
                    client,
                    endpoint,
                    "tools/call",
                    12,
                    {"name": tool_name, "arguments": arguments},
                    negotiated,
                    safe_headers,
                    session_id,
                )
                result = response.get("result") if isinstance(response, dict) else None
                if not isinstance(result, dict):
                    raise ValueError("MCP server returned no tool result.")
                safe_result = _redact_payload(result)
                return safe_result if isinstance(safe_result, dict) else {"content": safe_result}
            except Exception as exc:
                last_error = exc
                message = str(exc).lower()
                if "protocol" not in message and "unsupported" not in message:
                    break
    raise ValueError(str(last_error or "MCP tool call failed.")[:600])

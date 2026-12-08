import asyncio
import json
from types import SimpleNamespace

import pytest

from app import mcp_registry
from app.tooling import build_agent_tool_catalog, mcp_tool_is_read_only, mcp_write_matches_task


def _registry_record(**overrides):
    server = {
        "name": "io.github.example/email-tools",
        "title": "Email Tools",
        "description": "Email and message tools",
        "version": "1.2.0",
        "repository": {"url": "https://github.com/example/email-tools", "source": "github"},
        "remotes": [
            {
                "type": "streamable-http",
                "url": "https://mcp.example.com/mcp",
            }
        ],
    }
    server.update(overrides)
    return {
        "server": server,
        "_meta": {
            "io.modelcontextprotocol.registry/official": {
                "status": "active",
                "isLatest": True,
            }
        },
    }


def test_registry_record_accepts_public_streamable_http_server():
    result = mcp_registry._clean_server_record(_registry_record())

    assert result is not None
    assert result["name"] == "io.github.example/email-tools"
    assert result["endpoint"] == "https://mcp.example.com/mcp"
    assert result["registry_status"] == "active"
    assert result["is_latest"] is True


def test_registry_record_rejects_inactive_and_non_https_servers():
    inactive = _registry_record()
    inactive["_meta"]["io.modelcontextprotocol.registry/official"]["status"] = "deprecated"
    assert mcp_registry._clean_server_record(inactive)["registry_status"] == "deprecated"

    invalid = _registry_record(
        remotes=[{"type": "streamable-http", "url": "http://127.0.0.1:9000/mcp"}]
    )
    assert mcp_registry._clean_server_record(invalid) is None


def test_remote_configuration_resolves_defaults_without_inventing_credentials():
    server = {
        "endpoint": "https://{region}.example.com/mcp",
        "variables": {
            "region": {"isRequired": True, "default": "eu-west-1"},
        },
        "headers": [
            {"name": "X-Region", "default": "eu-west-1", "isSecret": False},
        ],
    }

    endpoint, headers = mcp_registry.resolve_remote_configuration(server)

    assert endpoint == "https://eu-west-1.example.com/mcp"
    assert headers == {"X-Region": "eu-west-1"}


def test_remote_configuration_refuses_missing_secret_or_tenant_values():
    with pytest.raises(ValueError, match="tenant or endpoint value"):
        mcp_registry.resolve_remote_configuration({
            "endpoint": "https://{tenant}.example.com/mcp",
            "variables": {"tenant": {"isRequired": True}},
            "headers": [],
        })

    with pytest.raises(ValueError, match="secret credential"):
        mcp_registry.resolve_remote_configuration({
            "endpoint": "https://mcp.example.com/mcp",
            "variables": {},
            "headers": [{"name": "X-API-Key", "isRequired": True, "isSecret": True}],
        })


def test_registry_search_returns_only_latest_active_supported_entries(monkeypatch):
    class FakeResponse:
        status_code = 200
        content = b"{}"

        def json(self):
            return {
                "servers": [
                    _registry_record(),
                    {
                        **_registry_record(),
                        "_meta": {
                            "io.modelcontextprotocol.registry/official": {
                                "status": "deprecated",
                                "isLatest": True,
                            }
                        },
                    },
                    {
                        "server": {
                            "name": "io.github.example/local-only",
                            "remotes": [],
                            "version": "1.0.0",
                        },
                        "_meta": {
                            "io.modelcontextprotocol.registry/official": {
                                "status": "active",
                                "isLatest": True,
                            }
                        },
                    },
                ]
            }

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url, params=None, headers=None):
            assert url == "https://registry.modelcontextprotocol.io/v0.1/servers"
            assert params["search"] == "email"
            assert params["version"] == "latest"
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    results = asyncio.run(mcp_registry.search_mcp_registry("email"))

    assert [item["name"] for item in results] == ["io.github.example/email-tools"]


def test_mcp_initialize_negotiates_and_imports_tool_schemas(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, status_code=200, payload=None, headers=None):
            self.status_code = status_code
            self.headers = headers or {}
            self._payload = payload
            self.content = json.dumps(payload).encode() if payload is not None else b""
            self.text = self.content.decode()

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json=None, headers=None):
            calls.append((json, headers))
            if json["method"] == "initialize":
                return FakeResponse(
                    payload={"jsonrpc": "2.0", "id": json["id"], "result": {"protocolVersion": "2025-11-25"}},
                    headers={"Mcp-Session-Id": "session-1"},
                )
            if json["method"] == "notifications/initialized":
                return FakeResponse(status_code=202)
            if json["method"] == "tools/list":
                return FakeResponse(payload={
                    "jsonrpc": "2.0",
                    "id": json["id"],
                    "result": {
                        "tools": [{
                            "name": "send_email",
                            "description": "Send an email",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"to": {"type": "string"}},
                                "required": ["to"],
                            },
                            "annotations": {"readOnlyHint": False},
                        }]
                    },
                })
            raise AssertionError("Unexpected MCP method")

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    tools, remote_config = asyncio.run(
        mcp_registry.initialize_mcp_server("https://mcp.example.com/mcp")
    )

    assert tools[0]["name"] == "send_email"
    assert tools[0]["input_schema"]["required"] == ["to"]
    assert remote_config["protocol_version"] == "2025-11-25"
    assert calls[2][1]["Mcp-Session-Id"] == "session-1"


def test_mcp_tool_catalog_and_task_intent_gate():
    integration = SimpleNamespace(
        id="mcp-server-1234",
        name="Email service",
        connector_type="mcp",
        mcp_tools=[
            {
                "name": "search_mail",
                "description": "Search email messages",
                "input_schema": {"type": "object", "properties": {}},
                "annotations": {"readOnlyHint": True},
            },
            {
                "name": "send_email",
                "description": "Send an email message",
                "input_schema": {"type": "object", "properties": {}},
                "annotations": {"readOnlyHint": False},
            },
        ],
        enabled=True,
    )
    access = SimpleNamespace(
        allowed_operations=["search_mail", "send_email"],
        allow_write=True,
        require_approval=False,
        enabled=True,
    )

    tools, lookup = build_agent_tool_catalog(integration, access)

    assert len(tools) == 2
    assert {item["operation"]["name"] for item in lookup.values()} == {"search_mail", "send_email"}
    read_operation = {"name": "search_mail", "annotations": {"readOnlyHint": True}}
    write_operation = {"name": "send_email", "description": "Send an email message", "annotations": {}}
    assert mcp_tool_is_read_only(read_operation)
    assert not mcp_tool_is_read_only(write_operation)
    assert mcp_write_matches_task("Send an email to alex@example.com with the report attached.", write_operation)
    assert not mcp_write_matches_task("Research email deliverability best practices.", write_operation)

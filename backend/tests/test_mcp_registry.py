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
    requested_terms = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps({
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
            }).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, params=None, headers=None):
            assert method == "GET"
            assert url == "https://registry.modelcontextprotocol.io/v0.1/servers"
            requested_terms.append(params["search"])
            assert params["version"] == "latest"
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    results = asyncio.run(mcp_registry.search_mcp_registry("email"))

    assert requested_terms == ["email", "mail", "messaging", "newsletter"]
    assert [item["name"] for item in results] == ["io.github.example/email-tools"]


def test_mcp_initialize_negotiates_modern_stateless_protocol_and_imports_tool_schemas(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, status_code=200, payload=None, headers=None):
            self.status_code = status_code
            self.headers = headers or {"content-type": "application/json"}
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
            if json["method"] == "server/discover":
                assert headers["MCP-Protocol-Version"] == "2026-07-28"
                assert headers["Mcp-Method"] == "server/discover"
                assert json["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
                return FakeResponse(payload={
                    "jsonrpc": "2.0",
                    "id": json["id"],
                    "result": {
                        "supportedVersions": ["2026-07-28"],
                        "capabilities": {"tools": {}},
                        "instructions": "Email service tools.",
                    },
                })
            if json["method"] == "tools/list":
                assert headers["MCP-Protocol-Version"] == "2026-07-28"
                assert headers["Mcp-Method"] == "tools/list"
                return FakeResponse(payload={
                    "jsonrpc": "2.0",
                    "id": json["id"],
                    "result": {
                        "tools": [{
                            "name": "send_email",
                            "description": "Send an email",
                            "inputSchema": {
                                "type": "object",
                                "properties": {
                                    "to": {"type": "string"},
                                    "region": {"type": "string", "x-mcp-header": "Region"},
                                },
                                "required": ["to"],
                            },
                            "annotations": {"readOnlyHint": False},
                        }]
                    },
                })
            raise AssertionError("Unexpected MCP method: " + json["method"])

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    tools, remote_config = asyncio.run(
        mcp_registry.initialize_mcp_server("https://mcp.example.com/mcp")
    )

    assert tools[0]["name"] == "send_email"
    assert tools[0]["input_schema"]["required"] == ["to"]
    assert tools[0]["header_parameters"] == [
        {"name": "Region", "path": ["region"], "type": "string"}
    ]
    assert remote_config["protocol_version"] == "2026-07-28"
    assert remote_config["server_instructions"] == "Email service tools."
    assert len(calls) == 2


def test_mcp_initialize_falls_back_to_legacy_handshake_servers(monkeypatch):
    calls = []

    class FakeResponse:
        def __init__(self, status_code=200, payload=None, headers=None):
            self.status_code = status_code
            self.headers = headers or {"content-type": "application/json"}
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
            if json["method"] == "server/discover":
                return FakeResponse(
                    status_code=404,
                    payload={"error": {"code": -32601, "message": "Method not found"}},
                )
            if json["method"] == "initialize":
                return FakeResponse(
                    payload={
                        "jsonrpc": "2.0",
                        "id": json["id"],
                        "result": {"protocolVersion": "2025-11-25"},
                    },
                    headers={"content-type": "application/json", "Mcp-Session-Id": "session-1"},
                )
            if json["method"] == "notifications/initialized":
                return FakeResponse(status_code=202)
            if json["method"] == "tools/list":
                return FakeResponse(payload={
                    "jsonrpc": "2.0",
                    "id": json["id"],
                    "result": {"tools": [{
                        "name": "search_mail",
                        "inputSchema": {"type": "object", "properties": {}},
                    }]},
                })
            raise AssertionError("Unexpected MCP method: " + json["method"])

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    tools, remote_config = asyncio.run(
        mcp_registry.initialize_mcp_server("https://mcp.example.com/mcp")
    )

    assert tools[0]["name"] == "search_mail"
    assert remote_config["protocol_version"] == "2025-11-25"
    assert any(call[0]["method"] == "initialize" for call in calls)
    assert any(call[0]["method"] == "notifications/initialized" for call in calls)
    assert any(headers.get("Mcp-Session-Id") == "session-1" for _, headers in calls if headers)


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
    delete_email_operation = {
        "name": "delete_email",
        "description": "Delete an email message",
        "annotations": {},
    }
    assert not mcp_write_matches_task("Send an email to Alex.", delete_email_operation)
    assert not mcp_write_matches_task(
        "Delete an old email from the inbox.",
        write_operation,
    )
    assert not mcp_write_matches_task(
        "Research how to send an email to Alex.",
        write_operation,
    )
    assert not mcp_write_matches_task(
        "Build a website that lets customers send email notifications.",
        write_operation,
    )
    assert mcp_write_matches_task(
        "Please send an email to Alex.",
        write_operation,
    )
    assert mcp_write_matches_task(
        "Build the website and then send an email summary.",
        write_operation,
    )
    assert mcp_write_matches_task(
        "Send an email to Alex.",
        {"name": "send_email"},
    )
    assert not mcp_write_matches_task(
        "Send an email to Alex.",
        {"name": "delete_email"},
    )
    assert not mcp_write_matches_task(
        "Send an email to Alex.",
        {"name": "delete_email", "description": "Send an email message"},
    )
    assert not mcp_tool_is_read_only({
        "name": "get_user",
        "description": "Delete a user account",
        "annotations": {"readOnlyHint": True},
    })
    image_operation = {
        "name": "create_image",
        "description": "Create an image from a prompt",
        "annotations": {},
    }
    unrelated_operation = {
        "name": "create_user_account",
        "description": "Create a user account",
        "annotations": {},
    }
    assert mcp_write_matches_task("Create an image of a red bicycle.", image_operation)
    assert mcp_write_matches_task("Design a logo for a coffee shop.", image_operation)
    assert not mcp_write_matches_task("Create an image of a red bicycle.", unrelated_operation)
    assert mcp_write_matches_task("Email Alex the report.", {"name": "send_email"})
    draft_operation = {
        "name": "create_email_draft",
        "description": "Create a draft email",
    }
    assert mcp_write_matches_task("Draft an email to Alex.", draft_operation)
    assert not mcp_tool_is_read_only({
        "name": "create_image",
        "annotations": {"readOnlyHint": True},
    })


def test_internal_product_tool_matches_specific_product_creation_queries():
    product_operation = {
        "name": "create_or_update_product",
        "description": (
            "Create or modify a software product, website, web page, landing page, web application, "
            "mobile app, game, dashboard, API, utility, source code, files, scripts or documentation."
        ),
    }
    queries = [
        "Create a landing page for my bakery.",
        "Build a mobile app for tracking habits.",
        "Create a game where a spaceship avoids asteroids.",
        "Make a project dashboard for our team.",
        "Develop a website for an online store.",
        "Create an API for the inventory system.",
    ]
    for query in queries:
        assert mcp_write_matches_task(query, product_operation), query

    assert not mcp_write_matches_task("Research the best dashboard frameworks.", product_operation)
    assert not mcp_write_matches_task("Do not create a website.", product_operation)




def test_modern_mcp_tool_call_includes_required_headers_and_schema_parameters(monkeypatch):
    calls = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}
        content = b'{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"sent"}],"isError":false}}'
        text = content.decode()

        def json(self):
            return json.loads(self.content)

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json=None, headers=None):
            calls.append((json, headers))
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    schema = {
        "type": "object",
        "properties": {
            "to": {"type": "string"},
            "region": {"type": "string", "x-mcp-header": "Region"},
        },
        "required": ["to", "region"],
    }
    result = asyncio.run(
        mcp_registry.call_mcp_tool(
            "https://mcp.example.com/mcp",
            "send_email",
            {"to": "alex@example.com", "region": "eu-west-1"},
            protocol_version="2026-07-28",
            input_schema=schema,
        )
    )

    payload, headers = calls[0]
    assert payload["method"] == "tools/call"
    assert payload["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] == "2026-07-28"
    assert headers["MCP-Protocol-Version"] == "2026-07-28"
    assert headers["Mcp-Method"] == "tools/call"
    assert headers["Mcp-Name"] == "send_email"
    assert headers["Mcp-Param-Region"] == "eu-west-1"
    assert result["content"][0]["text"] == "sent"



def test_registry_search_expands_affiliate_and_commerce_vocabulary(monkeypatch):
    requested_terms = []
    records = {
        "affiliate": [_registry_record(name="com.example/affiliate-tools", title="Affiliate Tools")],
        "marketing": [_registry_record(name="com.example/marketing-suite", title="Marketing Suite")],
        "commission": [_registry_record(name="com.example/affiliate-commission", title="Commission Tracking")],
        "commerce": [_registry_record(name="com.example/commerce-storefront", title="Commerce Storefront")],
        "advertising": [_registry_record(name="com.example/advertising-campaigns", title="Advertising Campaigns")],
        "campaign": [_registry_record(name="com.example/campaign-manager", title="Campaign Manager")],
    }

    class FakeResponse:
        status_code = 200

        def __init__(self, term):
            self.term = term

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps({"servers": records[self.term]}).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, params=None, headers=None):
            term = params["search"]
            requested_terms.append(term)
            return FakeResponse(term)

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    results = asyncio.run(mcp_registry.search_mcp_registry("affiliate marketing", limit=8))

    assert requested_terms == [
        "affiliate",
        "marketing",
        "commission",
        "advertising",
        "commerce",
        "campaign",
    ]
    assert len(requested_terms) <= mcp_registry.MCP_SEARCH_TERM_LIMIT
    assert {item["name"] for item in results} == {
        "com.example/affiliate-tools",
        "com.example/marketing-suite",
        "com.example/affiliate-commission",
        "com.example/commerce-storefront",
        "com.example/advertising-campaigns",
        "com.example/campaign-manager",
    }


def test_registry_search_expands_creative_finance_and_development_terms(monkeypatch):
    requested_terms = []

    class FakeResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps({"servers": []}).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, params=None, headers=None):
            requested_terms.append(params["search"])
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    async def verify(query, expected):
        requested_terms.clear()
        results = await mcp_registry.search_mcp_registry(query, limit=8)
        assert results == []
        assert requested_terms == expected
        assert len(requested_terms) <= mcp_registry.MCP_SEARCH_TERM_LIMIT

    async def scenario():
        await verify(
            "image video",
            ["image", "video", "media", "design", "animation", "image-generation"],
        )
        await verify(
            "finance investment",
            ["finance", "investment", "financial", "market-data", "investing", "stocks"],
        )
        await verify(
            "git code",
            ["git", "code", "github", "coding", "gitlab", "development"],
        )

    asyncio.run(scenario())


def test_registry_search_splits_multi_capability_queries_and_ranks_matching_names(monkeypatch):
    requested_terms = []

    class FakeResponse:
        def __init__(self, records):
            self.records = records
            self.status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield json.dumps({"servers": self.records}).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, params=None, headers=None):
            term = params["search"]
            requested_terms.append(term)
            if term == "image":
                return FakeResponse([
                    _registry_record(name="com.example/image-tools"),
                    _registry_record(name="com.example/image-video-suite"),
                ])
            if term == "video":
                return FakeResponse([
                    _registry_record(name="com.example/video-tools"),
                    _registry_record(name="com.example/image-video-suite"),
                ])
            if term in {"media", "design", "animation", "image-generation"}:
                return FakeResponse([])
            raise AssertionError("Unexpected search term: " + term)

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    results = asyncio.run(mcp_registry.search_mcp_registry("create image and video", limit=5))

    assert requested_terms == ["image", "video", "media", "design", "animation", "image-generation"]
    assert [item["name"] for item in results] == [
        "com.example/image-video-suite",
        "com.example/image-tools",
        "com.example/video-tools",
    ]



def test_modern_mcp_input_required_result_is_not_reported_as_complete(monkeypatch):
    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}
        content = (
            b'{"jsonrpc":"2.0","id":1,"result":{'
            b'"resultType":"input_required",'
            b'"inputRequests":{"account":{"method":"elicitation/create","params":{"message":"Provide login"}}},'
            b'"requestState":"opaque"}}'
        )
        text = content.decode()

        def json(self):
            return json.loads(self.content)

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, *args, **kwargs):
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(mcp_registry.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(mcp_registry, "_assert_safe_destination", allow_destination)

    with pytest.raises(ValueError, match="will not invent user consent"):
        asyncio.run(
            mcp_registry.call_mcp_tool(
                "https://mcp.example.com/mcp",
                "create_project",
                {},
                protocol_version="2026-07-28",
            )
        )



def test_remote_configuration_accepts_owner_supplied_header_and_endpoint_variables():
    server = {
        "endpoint": "https://{tenant}.example.com/mcp",
        "variables": {
            "tenant": {"isRequired": True, "isSecret": False},
        },
        "headers": [
            {"name": "X-Workspace", "default": "default", "isSecret": False, "isRequired": True},
            {"name": "X-API-Key", "isSecret": True, "isRequired": True},
        ],
    }

    endpoint, headers = mcp_registry.resolve_remote_configuration(
        server,
        provided_headers={"X-Workspace": "workspace-a", "X-API-Key": "secret-value"},
        provided_variables={"tenant": "tenant-a"},
    )

    assert endpoint == "https://tenant-a.example.com/mcp"
    assert headers == {
        "X-Workspace": "workspace-a",
        "X-API-Key": "secret-value",
    }


def test_remote_configuration_rejects_secret_endpoint_variables_and_unknown_headers():
    with pytest.raises(ValueError, match="marked secret"):
        mcp_registry.resolve_remote_configuration(
            {
                "endpoint": "https://{token}.example.com/mcp",
                "variables": {"token": {"isRequired": True, "isSecret": True}},
                "headers": [],
            },
            provided_variables={"token": "do-not-place-secrets-in-urls"},
        )

    with pytest.raises(ValueError, match="undeclared HTTP header"):
        mcp_registry.resolve_remote_configuration(
            {
                "endpoint": "https://mcp.example.com/mcp",
                "variables": {},
                "headers": [],
            },
            provided_headers={"X-Unknown": "value"},
        )

import asyncio
import base64
from types import SimpleNamespace

import pytest

from app.tooling import (
    _assert_safe_destination,
    _redact_payload,
    build_agent_tool_catalog,
    execute_openapi_operation,
    integration_basic_operation_ids,
    fetch_openapi_document,
    mcp_write_matches_task,
    validate_openapi_spec,
)


OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "Example service", "version": "1.0.0"},
    "paths": {
        "/v1/messages": {
            "get": {
                "operationId": "listMessages",
                "summary": "List messages",
                "parameters": [
                    {
                        "name": "limit",
                        "in": "query",
                        "required": False,
                        "schema": {"type": "integer", "minimum": 1},
                    }
                ],
            },
            "post": {
                "operationId": "sendMessage",
                "summary": "Send a message",
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": {"type": "object"}}},
                },
            },
        },
        "/v1/users/{user_id}": {
            "get": {
                "operationId": "getUser",
                "parameters": [
                    {
                        "name": "user_id",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "string"},
                    }
                ],
            }
        },
    },
}


def _integration(**overrides):
    values = {
        "id": "integration-1234",
        "name": "Example service",
        "base_url": "https://api.example.com",
        "openapi_spec": OPENAPI,
        "auth_type": "bearer",
        "credential_header": "Authorization",
        "credential_prefix": "Bearer ",
        "allow_private_network": False,
        "enabled": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _access(**overrides):
    values = {
        "allowed_operations": ["*"],
        "authorization_status": "approved",
        "allow_write": False,
        "require_approval": True,
        "enabled": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_pending_agent_plugin_request_exposes_no_tools_until_user_approves():
    integration = _integration(
        connector_type="mcp",
        openapi_spec=None,
        mcp_tools=[{
            "name": "search_mail",
            "description": "Search messages",
            "input_schema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True},
        }],
    )
    pending = _access(
        allowed_operations=[],
        enabled=False,
        authorization_status="pending",
    )
    definitions, lookup = build_agent_tool_catalog(integration, pending)
    assert definitions == []
    assert lookup == {}

    approved = _access(
        allowed_operations=["search_mail"],
        enabled=True,
        authorization_status="approved",
    )
    definitions, lookup = build_agent_tool_catalog(integration, approved)
    assert len(definitions) == 1
    assert "search_mail" in next(iter(lookup.values()))["operation"]["name"]


def test_access_without_authorization_status_fails_closed():
    integration = _integration()
    legacy_access = SimpleNamespace(
        allowed_operations=["*"],
        allow_write=True,
        require_approval=False,
        enabled=True,
    )
    definitions, lookup = build_agent_tool_catalog(integration, legacy_access)
    assert definitions == []
    assert lookup == {}


def test_openapi_parser_discovers_read_and_write_operations():
    operations = validate_openapi_spec(OPENAPI)

    assert [item["operation_id"] for item in operations] == [
        "listMessages",
        "sendMessage",
        "getUser",
    ]
    assert operations[0]["parameter_locations"] == {"limit": "query"}
    assert operations[1]["has_json_body"] is True
    assert "body" in operations[1]["required"]
    assert operations[2]["required"] == ["user_id"]


def test_openapi_parser_rejects_duplicate_operation_ids():
    invalid = {
        **OPENAPI,
        "paths": {
            "/one": {"get": {"operationId": "duplicate"}},
            "/two": {"get": {"operationId": "duplicate"}},
        },
    }

    with pytest.raises(ValueError, match="must be unique"):
        validate_openapi_spec(invalid)


def test_basic_openapi_permissions_are_read_only_and_important_ops_are_gated():
    integration = _integration()
    basic_operations = integration_basic_operation_ids(integration)

    assert basic_operations == ["listMessages", "getUser"]
    tools, lookup = build_agent_tool_catalog(
        integration,
        _access(allowed_operations=basic_operations, allow_write=False),
    )

    assert len(tools) == 3
    by_operation = {
        item["operation"]["operation_id"]: item
        for item in lookup.values()
    }
    assert by_operation["listMessages"]["requires_authorization"] is False
    assert by_operation["getUser"]["requires_authorization"] is False
    assert by_operation["sendMessage"]["requires_authorization"] is True


def test_important_openapi_permission_becomes_available_after_explicit_grant():
    integration = _integration()
    tools, lookup = build_agent_tool_catalog(
        integration,
        _access(allowed_operations=["sendMessage"], allow_write=True),
    )

    by_operation = {
        item["operation"]["operation_id"]: item
        for item in lookup.values()
    }
    assert len(tools) == 3
    assert by_operation["sendMessage"]["requires_authorization"] is False
    assert by_operation["listMessages"]["requires_authorization"] is True


def test_ungranted_operations_are_available_only_as_permission_gated_tools():
    tools, lookup = build_agent_tool_catalog(
        _integration(),
        _access(allowed_operations=[], allow_write=False),
    )

    assert len(tools) == 3
    assert all(item["requires_authorization"] is True for item in lookup.values())


def test_basic_mcp_permissions_include_only_read_only_tools():
    integration = _integration(
        connector_type="mcp",
        openapi_spec=None,
        mcp_tools=[
            {
                "name": "search_mail",
                "description": "Search mail",
                "annotations": {"readOnlyHint": True},
            },
            {
                "name": "send_mail",
                "description": "Send mail",
                "annotations": {"readOnlyHint": False},
            },
        ],
    )

    assert integration_basic_operation_ids(integration) == ["search_mail"]
    tools, lookup = build_agent_tool_catalog(
        integration,
        _access(allowed_operations=["search_mail"], allow_write=False),
    )
    by_operation = {
        item["operation"]["name"]: item
        for item in lookup.values()
    }
    assert len(tools) == 2
    assert by_operation["search_mail"]["requires_authorization"] is False
    assert by_operation["send_mail"]["requires_authorization"] is True


def test_private_network_destinations_are_blocked_by_default():
    with pytest.raises(ValueError, match="private, local"):
        asyncio.run(_assert_safe_destination("https://127.0.0.1", False))


def test_private_network_access_requires_an_explicit_opt_in():
    assert asyncio.run(_assert_safe_destination("http://127.0.0.1:8080", True)) is None


def test_execution_rejects_missing_path_parameters_before_network_request():
    integration = _integration(
        base_url="http://127.0.0.1:9000",
        allow_private_network=True,
    )
    operation = next(
        item for item in validate_openapi_spec(OPENAPI)
        if item["operation_id"] == "getUser"
    )

    with pytest.raises(ValueError, match="Missing required API parameter"):
        asyncio.run(
            execute_openapi_operation(integration, operation, {}, "secret")
        )


def test_execution_requires_required_json_body():
    integration = _integration(
        base_url="http://127.0.0.1:9000",
        allow_private_network=True,
    )
    operation = next(
        item for item in validate_openapi_spec(OPENAPI)
        if item["operation_id"] == "sendMessage"
    )

    with pytest.raises(ValueError, match="requires a JSON request body"):
        asyncio.run(
            execute_openapi_operation(integration, operation, {}, "secret")
        )


def test_tool_response_redacts_secret_fields_and_inline_tokens():
    result = _redact_payload({
        "message": "authorization: Bearer abc.def.ghi",
        "api_key": "dont-show",
        "nested": {"access_token": "also-secret", "status": "ok"},
    })

    assert result["api_key"] == "[REDACTED]"
    assert result["nested"]["access_token"] == "[REDACTED]"
    assert "abc.def.ghi" not in result["message"]
    assert result["nested"]["status"] == "ok"



def test_fetch_openapi_document_loads_bounded_json(monkeypatch):
    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/json"}
        encoding = "utf-8"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            import json
            yield json.dumps(OPENAPI).encode("utf-8")

    class FakeClient:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, headers=None):
            assert method == "GET"
            assert url == "https://api.example.com/openapi.json"
            assert headers == {"Accept": "application/json"}
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr("app.tooling.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.tooling._assert_safe_destination", allow_destination)

    result = asyncio.run(fetch_openapi_document("https://api.example.com/openapi.json"))

    assert result["openapi"] == "3.0.3"
    assert "paths" in result



def test_openapi_binary_image_response_is_returned_as_media_content(monkeypatch):
    class FakeResponse:
        status_code = 200
        headers = {
            "content-type": "image/png",
            "content-length": "8",
            "content-disposition": 'inline; filename="product image.png"',
        }
        encoding = "utf-8"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield b"png-"
            yield b"data"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, method, url, params=None, json=None, headers=None):
            assert method == "GET"
            assert url == "https://api.example.com/v1/image"
            assert headers["Accept"] == "application/json, text/*, image/*, video/*, audio/*, application/pdf, application/octet-stream"
            assert headers["Authorization"] == "Bearer service-secret"
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr("app.tooling.httpx.AsyncClient", FakeClient)
    monkeypatch.setattr("app.tooling._assert_safe_destination", allow_destination)

    operation = {
        "method": "GET",
        "path": "/v1/image",
        "parameter_locations": {},
        "required": [],
        "has_json_body": False,
    }
    result = asyncio.run(
        execute_openapi_operation(_integration(), operation, {}, "service-secret")
    )

    media = result["media_content"]
    assert media["type"] == "image"
    assert media["mimeType"] == "image/png"
    assert media["name"] == "product-image.png"
    assert base64.b64decode(media["data"]) == b"png-data"
    assert "media_content" not in result["body"]
    assert result["status_code"] == 200


def test_openapi_binary_media_response_respects_size_limit(monkeypatch):
    from app import tooling

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "video/mp4"}
        encoding = "utf-8"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def aiter_bytes(self):
            yield b"0123456789"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        def stream(self, *args, **kwargs):
            return FakeResponse()

    async def allow_destination(*args, **kwargs):
        return None

    monkeypatch.setattr(tooling.httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(tooling, "_assert_safe_destination", allow_destination)
    monkeypatch.setattr(tooling, "MAX_OPENAPI_MEDIA_BYTES", 5)

    result = asyncio.run(
        execute_openapi_operation(
            _integration(),
            {
                "method": "GET",
                "path": "/v1/video",
                "parameter_locations": {},
                "required": [],
                "has_json_body": False,
            },
            {},
            None,
        )
    )

    assert result["truncated"] is True
    assert "media_content" not in result
    assert "too large" in result["body"]

def test_make_a_commit_on_named_github_repository_matches_publish_intent():
    publisher = {
        "name": "publish_workspace_product_to_github",
        "description": "Publish a workspace product to GitHub.",
    }
    exact_request = (
        "Inspect https://github.com/acme/widget. "
        "Please make a commit on the repository."
    )
    explanatory_question = "Explain how to make a commit on a GitHub repository."

    assert mcp_write_matches_task(exact_request, publisher) is True
    assert mcp_write_matches_task(explanatory_question, publisher) is False


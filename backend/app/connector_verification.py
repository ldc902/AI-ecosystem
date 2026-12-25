"""Owner-invoked, read-only verification for saved agent connector access.

This endpoint verifies one selected agent's existing read grants against remote
connectors. It never invokes MCP tools, never executes non-GET OpenAPI calls,
and never exposes remote response bodies or saved credentials.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from uuid import uuid4
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_session
from app.github_git import check_github_connection, supports_github_remote
from app.google_workspace import GOOGLE_DATA_SCOPES, verify_google_workspace_connection
from app.integration_permissions import (
    integration_operation_details,
    is_github_oauth_integration,
    is_google_workspace_oauth_integration,
)
from app.mcp_registry import initialize_mcp_server
from app.models import (
    Agent,
    AgentIntegrationAccess,
    AgentToolAction,
    IntegrationConnection,
    Provider,
    WorkspaceOAuthAccount,
)
from app.security import constant_time_equal, decrypt_secret
from app.tooling import execute_openapi_operation, mcp_tool_is_read_only, validate_openapi_spec


router = APIRouter(prefix="/api/v1/integrations", tags=["integrations"])


class ConnectorVerificationRequest(BaseModel):
    agent_id: str = Field(min_length=1, max_length=36)
    # OpenAPI requires the owner to choose the exact read operation. No
    # arguments are accepted by this endpoint, so required parameters fail closed.
    operation_id: str | None = Field(default=None, min_length=1, max_length=150)


def _require_owner_key(request: Request) -> None:
    expected = str(settings.app_api_key or "").strip()
    supplied = request.headers.get("authorization", "")
    token = supplied[7:].strip() if supplied.lower().startswith("bearer ") else ""
    if not expected or not token or not constant_time_equal(token, expected):
        raise HTTPException(
            status_code=403,
            detail="Owner connector verification requires a configured application key.",
        )


def _allowed_read_operations(
    integration: IntegrationConnection,
    access: AgentIntegrationAccess,
) -> tuple[list[dict[str, Any]], set[str]]:
    operations = integration_operation_details(integration)
    read_ids = {
        str(item["operation_id"])
        for item in operations
        if item.get("permission") == "read"
    }
    grants = {str(item) for item in (access.allowed_operations or [])}
    allowed = read_ids if "*" in grants else read_ids.intersection(grants)
    return operations, allowed


def _blocked(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"status": "blocked", "code": code, "message": message, **extra}


def _mcp_headers(integration: IntegrationConnection) -> dict[str, str]:
    config = integration.remote_config if isinstance(integration.remote_config, dict) else {}
    configured_headers = config.get("headers") if isinstance(config.get("headers"), dict) else {}
    headers = {
        str(name): str(value)
        for name, value in configured_headers.items()
        if isinstance(name, str) and isinstance(value, (str, int, float))
    }
    if integration.credential_encrypted:
        credential = decrypt_secret(integration.credential_encrypted)
        try:
            document = json.loads(credential or "{}")
        except (ValueError, TypeError):
            document = None
        if isinstance(document, dict) and document.get("kind") == "mcp_registry_credentials_v1":
            supplied_headers = document.get("headers")
            if not isinstance(supplied_headers, dict):
                raise ValueError("The saved MCP credential bundle is incomplete.")
            for name, value in supplied_headers.items():
                header_name = str(name)
                header_value = str(value)
                if (
                    not re.fullmatch(r"[A-Za-z0-9-]{1,100}", header_name)
                    or "\r" in header_value
                    or "\n" in header_value
                    or len(header_value) > 8000
                ):
                    raise ValueError("The saved MCP credential bundle contains an invalid header.")
                headers[header_name] = header_value
        else:
            header_name = str(integration.credential_header or "Authorization")
            if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", header_name):
                raise ValueError("The saved MCP credential header is invalid.")
            headers[header_name] = str(integration.credential_prefix or "") + credential
    return headers


async def _verify_google(
    session: AsyncSession,
    allowed_reads: set[str],
) -> dict[str, Any]:
    verify_gmail = "search_gmail" in allowed_reads
    verify_drive = "search_drive" in allowed_reads
    if not verify_gmail and not verify_drive:
        return _blocked(
            "agent_read_grant_missing",
            "The selected agent has no granted Google Workspace read operation.",
        )
    required_scopes = set()
    if verify_gmail:
        required_scopes.add("https://www.googleapis.com/auth/gmail.readonly")
    if verify_drive:
        required_scopes.add("https://www.googleapis.com/auth/drive.readonly")
    account = await session.get(WorkspaceOAuthAccount, "google")
    if account is None:
        return _blocked("oauth_account_missing", "No saved Google Workspace OAuth account exists.")
    granted = (
        {str(item).strip() for item in account.granted_scopes if str(item).strip()}
        if isinstance(account.granted_scopes, (list, tuple, set))
        else set()
    )
    missing_scopes = sorted(required_scopes - granted)
    if missing_scopes:
        return _blocked(
            "oauth_scopes_insufficient",
            "The saved Google grant does not include every required read-only data scope.",
            missing_scopes=missing_scopes,
        )
    try:
        credential_document = json.loads(decrypt_secret(account.credential_encrypted) or "{}")
    except (ValueError, TypeError, RuntimeError):
        return _blocked("oauth_credential_unreadable", "The saved Google OAuth credential cannot be read.")
    if not isinstance(credential_document, dict) or not credential_document.get("refresh_token"):
        return _blocked("oauth_refresh_grant_missing", "The saved Google offline refresh grant is incomplete.")
    result = await verify_google_workspace_connection(
        session,
        account,
        verify_gmail=verify_gmail,
        verify_drive=verify_drive,
    )
    expected_checks = (
        ({"gmail_read"} if verify_gmail else set())
        | ({"drive_read"} if verify_drive else set())
    )
    checks = result.get("checks") if isinstance(result, dict) else {}
    if not isinstance(checks, dict) or set(checks) != expected_checks:
        return {"status": "failed", "code": "provider_check_incomplete", "message": "Google did not complete the selected read-only checks."}
    return {
        "status": "verified",
        "code": "google_read_access_verified",
        "message": "Google accepted both limited read-only API checks.",
        "checked_operations": (
            (["search_gmail"] if verify_gmail else [])
            + (["search_drive"] if verify_drive else [])
        ),
        "http_statuses": checks,
        "token_refreshed": bool(result.get("token_refreshed")),
        "response_data_returned": False,
    }


async def verify_agent_connector(
    session: AsyncSession,
    *,
    integration_id: str,
    agent_id: str,
    operation_id: str | None = None,
) -> dict[str, Any]:
    """Verify one enabled connector using only the selected agent's saved read grants."""
    started = time.perf_counter()
    agent = await session.get(Agent, agent_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="Agent not found.")
    integration = await session.get(IntegrationConnection, integration_id)
    if integration is None:
        raise HTTPException(status_code=404, detail="Integration not found.")

    result: dict[str, Any]
    audit_operation = str(operation_id or "connection_check")[:150]
    audit_method = "GET"
    audit_path = "/read-only-connection-verification"
    try:
        if not agent.enabled:
            result = _blocked("agent_disabled", "The selected agent is disabled.")
        elif not integration.enabled:
            result = _blocked("integration_disabled", "The selected integration is disabled.")
        else:
            access = await session.scalar(
                select(AgentIntegrationAccess).where(
                    AgentIntegrationAccess.agent_id == agent_id,
                    AgentIntegrationAccess.integration_id == integration_id,
                )
            )
            if access is None:
                result = _blocked("agent_access_missing", "The selected agent has no saved access record for this integration.")
            else:
                operations, allowed_reads = _allowed_read_operations(integration, access)
                if is_google_workspace_oauth_integration(integration):
                    audit_method = "GET"
                    audit_operation = "search_gmail_and_drive"
                    result = await _verify_google(session, allowed_reads)
                elif is_github_oauth_integration(integration):
                    audit_operation = "check_connection"
                    if audit_operation not in allowed_reads:
                        result = _blocked("agent_read_grant_missing", "The selected agent is not granted the GitHub account check operation.")
                    else:
                        provider = await session.scalar(
                            select(Provider).where(Provider.provider_type == "github")
                        )
                        if provider is None or not provider.enabled or not provider.api_key_encrypted:
                            result = _blocked("github_credential_missing", "No enabled saved GitHub credential is available.")
                        else:
                            token = decrypt_secret(provider.api_key_encrypted)
                            runtime_provider = SimpleNamespace(
                                provider_type="github",
                                enabled=bool(provider.enabled),
                                api_base=provider.api_base,
                                api_key=token,
                            )
                            if not supports_github_remote(runtime_provider):
                                result = _blocked("github_provider_configuration_invalid", "The saved GitHub API host or credential configuration is not supported.")
                            else:
                                await check_github_connection(token)
                                result = {
                                    "status": "verified",
                                    "code": "github_account_read_verified",
                                    "message": "GitHub accepted the saved workspace credential.",
                                    "checked_operations": ["check_connection"],
                                    "request_count": 1,
                                    "response_data_returned": False,
                                }
                elif str(integration.connector_type or "").lower() == "mcp":
                    audit_method = "MCP"
                    audit_operation = "initialize_and_tools_list"
                    audit_path = "/initialize-and-tools-list"
                    saved_tools = {
                        str(item.get("name")): item
                        for item in (integration.mcp_tools or [])
                        if isinstance(item, dict) and item.get("name")
                    }
                    allowed_saved_reads = {
                        name for name, item in saved_tools.items()
                        if name in allowed_reads and mcp_tool_is_read_only(item)
                    }
                    if not allowed_saved_reads:
                        result = _blocked("agent_read_grant_missing", "The selected agent has no granted read-only MCP tool in the saved tool catalogue.")
                    else:
                        endpoint = str(integration.remote_url or integration.base_url or "").strip()
                        remote_tools, protocol = await initialize_mcp_server(
                            endpoint,
                            _mcp_headers(integration),
                        )
                        remote_names = {
                            str(item.get("name"))
                            for item in remote_tools
                            if isinstance(item, dict) and item.get("name")
                        }
                        matching = allowed_saved_reads.intersection(remote_names)
                        result = {
                            "status": "verified" if matching else "partial",
                            "code": "mcp_read_tools_available" if matching else "mcp_read_tool_inventory_changed",
                            "message": (
                                "The MCP server completed discovery and exposed at least one granted read-only tool."
                                if matching
                                else "The MCP server is reachable, but none of this agent's saved read-only grants matched the remote tool list."
                            ),
                            "protocol_version": str(protocol.get("protocol_version") or "")[:40],
                            "remote_tool_count": len(remote_names),
                            "granted_read_tool_count": len(allowed_saved_reads),
                            "matching_read_tool_count": len(matching),
                            "tool_calls_executed": 0,
                            "response_data_returned": False,
                        }
                elif str(integration.connector_type or "").lower() == "openapi":
                    if not operation_id:
                        result = _blocked("operation_id_required", "Select one exact GET operation ID for OpenAPI verification.")
                    else:
                        operation = next(
                            (
                                item for item in validate_openapi_spec(integration.openapi_spec or {})
                                if item["operation_id"] == operation_id
                            ),
                            None,
                        )
                        declared = next(
                            (
                                item for item in operations
                                if item.get("operation_id") == operation_id
                                and item.get("permission") == "read"
                            ),
                            None,
                        )
                        if operation is None or declared is None or operation["method"] != "GET":
                            result = _blocked("read_get_operation_required", "Only an existing, granted OpenAPI GET operation can be verified.")
                        elif operation["required"] or operation["has_json_body"]:
                            result = _blocked("operation_requires_input", "This GET operation requires input; the verifier will not invent or forward parameters.")
                        elif operation_id not in allowed_reads:
                            result = _blocked("agent_read_grant_missing", "The selected agent is not granted this OpenAPI read operation.")
                        else:
                            credential = None
                            if integration.credential_encrypted:
                                credential = decrypt_secret(integration.credential_encrypted)
                            remote_result = await execute_openapi_operation(
                                integration,
                                operation,
                                {},
                                credential,
                            )
                            status_code = int(remote_result.get("status_code") or 0)
                            result = {
                                "status": "verified" if 200 <= status_code < 300 else "failed",
                                "code": "openapi_get_verified" if 200 <= status_code < 300 else "openapi_get_rejected",
                                "message": "The selected OpenAPI GET operation responded." if 200 <= status_code < 300 else "The selected OpenAPI GET operation did not return a successful status.",
                                "checked_operations": [operation_id],
                                "http_status": status_code,
                                "response_data_returned": False,
                            }
                else:
                    result = _blocked("unsupported_connector_type", "This connector type does not yet have a safe remote verification adapter.")
    except HTTPException:
        raise
    except Exception as exc:
        result = {
            "status": "failed",
            "code": "remote_verification_failed",
            "error_type": type(exc).__name__[:100],
            "message": "The remote connector check did not complete. Inspect its configuration and reauthorize if required.",
            "response_data_returned": False,
        }

    status = str(result.get("status") or "failed")
    code = str(result.get("code") or "remote_verification_failed")
    checked_at = datetime.now(timezone.utc)
    integration.last_health_check_at = checked_at
    integration.last_health_error = None if status == "verified" else code[:500]
    action = AgentToolAction(
        id=str(uuid4()),
        run_id=None,
        agent_id=agent.id,
        agent_name=agent.name,
        integration_id=integration.id,
        integration_name=integration.name,
        tool_name="verify_connector_read_only",
        operation_id=audit_operation,
        http_method=audit_method,
        path=audit_path,
        arguments={
            "owner_invoked": True,
            "verification_mode": str(integration.connector_type or "")[:30],
            "operation_id": str(operation_id or "")[:150],
        },
        status="executed" if status == "verified" else "failed" if status == "failed" else "blocked",
        result=json.dumps({
            "status": status,
            "code": code,
            "response_data_returned": False,
            "tool_calls_executed": int(result.get("tool_calls_executed") or 0),
        }, ensure_ascii=False),
        error=code if status != "verified" else None,
        created_at=checked_at,
        completed_at=checked_at,
    )
    session.add(action)
    await session.commit()
    return {
        **result,
        "integration_id": integration.id,
        "integration_name": integration.name,
        "connector_type": integration.connector_type,
        "agent_id": agent.id,
        "checked_at": checked_at.isoformat(),
        "duration_ms": max(0, round((time.perf_counter() - started) * 1000)),
        "external_writes_executed": False,
        "mcp_tool_calls_executed": 0,
        "response_data_returned": False,
    }


@router.post("/{integration_id}/verify")
async def owner_verify_agent_connector(
    integration_id: str,
    payload: ConnectorVerificationRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """Owner-invoked remote check; requires an explicitly configured workspace API key."""
    _require_owner_key(request)
    return await verify_agent_connector(
        session,
        integration_id=integration_id,
        agent_id=payload.agent_id,
        operation_id=payload.operation_id,
    )

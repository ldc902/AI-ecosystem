"""Shared defaults and checks for workspace-wide integration permissions."""
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Agent, AgentIntegrationAccess
from app.tooling import mcp_tool_is_read_only, validate_openapi_spec



GITHUB_NATIVE_OPERATIONS: tuple[dict[str, str], ...] = (
    {"operation_id": "check_connection", "method": "GitHub tool", "path": "", "summary": "Check the connected GitHub account", "permission": "read"},
    {"operation_id": "diagnose_repository", "method": "GitHub tool", "path": "", "summary": "Check GitHub identity and repository permissions", "permission": "read"},
    {"operation_id": "list_repositories", "method": "GitHub tool", "path": "", "summary": "List repositories available to the connected account", "permission": "read"},
    {"operation_id": "inspect_repository", "method": "GitHub tool", "path": "", "summary": "Read repository details and access permissions", "permission": "read"},
    {"operation_id": "list_branches", "method": "GitHub tool", "path": "", "summary": "List repository branches", "permission": "read"},
    {"operation_id": "list_commits", "method": "GitHub tool", "path": "", "summary": "Read recent repository commits", "permission": "read"},
    {"operation_id": "inspect_commit", "method": "GitHub tool", "path": "", "summary": "Read commit details and changed files", "permission": "read"},
    {"operation_id": "clone_repository", "method": "GitHub tool", "path": "", "summary": "Read a repository into a workspace product", "permission": "read"},
    {"operation_id": "pull", "method": "GitHub tool", "path": "", "summary": "Update a workspace product from its GitHub remote", "permission": "update"},
    {"operation_id": "create_branch", "method": "GitHub tool", "path": "", "summary": "Create a repository branch", "permission": "write"},
    {"operation_id": "push", "method": "GitHub tool", "path": "", "summary": "Push workspace product changes to a branch", "permission": "write"},
    {"operation_id": "commit_file", "method": "GitHub tool", "path": "", "summary": "Create or update a repository file in a commit", "permission": "write"},
    {"operation_id": "list_pull_requests", "method": "GitHub tool", "path": "", "summary": "List repository pull requests", "permission": "read"},
    {"operation_id": "inspect_pull_request", "method": "GitHub tool", "path": "", "summary": "Read pull request details", "permission": "read"},
    {"operation_id": "create_pull_request", "method": "GitHub tool", "path": "", "summary": "Open a pull request", "permission": "write"},
    {"operation_id": "submit_review", "method": "GitHub tool", "path": "", "summary": "Submit a pull request review", "permission": "write"},
    {"operation_id": "merge_pull_request", "method": "GitHub tool", "path": "", "summary": "Merge a pull request", "permission": "write"},
    {"operation_id": "check_ci", "method": "GitHub tool", "path": "", "summary": "Read commit and workflow check results", "permission": "read"},
    {"operation_id": "publish_workspace_product_to_github", "method": "GitHub tool", "path": "", "summary": "Publish a workspace product to a new GitHub review branch", "permission": "write"},
)


GOOGLE_WORKSPACE_NATIVE_OPERATIONS: tuple[dict[str, str], ...] = (
    {"operation_id": "search_gmail", "method": "GET", "path": "/gmail/v1/users/me/messages", "summary": "Search Gmail messages", "permission": "read"},
    {"operation_id": "read_gmail_message", "method": "GET", "path": "/gmail/v1/users/me/messages/{message_id}", "summary": "Read a Gmail message", "permission": "read"},
    {"operation_id": "search_drive", "method": "GET", "path": "/drive/v3/files", "summary": "Search Google Drive files", "permission": "read"},
    {"operation_id": "read_drive_file", "method": "GET", "path": "/drive/v3/files/{file_id}", "summary": "Read a Google Drive file", "permission": "read"},
)

BUILTIN_PLUGIN_OPERATIONS: dict[str, tuple[dict[str, str], ...]] = {
    "resend-email-sender": (
        {"operation_id": "send_workspace_email", "method": "POST", "path": "/emails", "summary": "Send an email using the workspace Resend account", "permission": "write"},
    ),
    "fal-video-generator": (
        {"operation_id": "generate_workspace_video", "method": "POST", "path": "/kling/v4/text-to-video", "summary": "Generate an MP4 video using fal.ai Kling", "permission": "write"},
    ),
    "openai-image-generator": (
        {"operation_id": "generate_workspace_image", "method": "POST", "path": "/v1/images/generations", "summary": "Generate an image using OpenAI GPT Image", "permission": "write"},
        {"operation_id": "generate_workspace_animation", "method": "POST", "path": "/v1/images/generations", "summary": "Generate an animated image using OpenAI GPT Image", "permission": "write"},
    ),
}


def builtin_plugin_operations(integration) -> list[dict[str, str]] | None:
    """Return a native service catalogue only for its reserved workspace service ID."""
    service_id = str(getattr(integration, "id", "") or "")
    operations = BUILTIN_PLUGIN_OPERATIONS.get(service_id)
    return [dict(item) for item in operations] if operations is not None else None


def is_google_workspace_oauth_integration(integration) -> bool:
    """Identify the native Google Workspace OAuth connection and its legacy placeholder."""
    connector_type = str(getattr(integration, "connector_type", "") or "").lower()
    if connector_type not in {"oauth", "openapi"}:
        return False
    # Do not hijack a real, manually configured OpenAPI document just because
    # its display name happens to contain Google Workspace.
    if connector_type == "openapi" and getattr(integration, "openapi_spec", None):
        return False
    name = str(getattr(integration, "name", "") or "").strip().lower()
    markers = " ".join(
        str(getattr(integration, key, "") or "")
        for key in ("base_url", "remote_url", "registry_name")
    ).lower()
    return (
        name in {"google workspace", "google workspace account"}
        or "oauth:google" in markers
    )


def is_github_oauth_integration(integration) -> bool:
    """Identify the workspace's native GitHub OAuth connection, not arbitrary API services."""
    if str(getattr(integration, "connector_type", "") or "").lower() != "oauth":
        return False
    name = str(getattr(integration, "name", "") or "").strip().lower()
    markers = " ".join(
        str(getattr(integration, key, "") or "")
        for key in ("base_url", "remote_url", "registry_name")
    ).lower()
    return (
        name in {"github", "github account", "github repository publishing"}
        or "oauth:github" in markers
    )


def integration_operation_ids(integration) -> list[str]:
    """Return stable operation names for either supported connector type."""
    if is_github_oauth_integration(integration):
        return [item["operation_id"] for item in GITHUB_NATIVE_OPERATIONS]
    if is_google_workspace_oauth_integration(integration):
        return [item["operation_id"] for item in GOOGLE_WORKSPACE_NATIVE_OPERATIONS]
    builtin_operations = builtin_plugin_operations(integration)
    if builtin_operations is not None:
        return [item["operation_id"] for item in builtin_operations]
    if getattr(integration, "connector_type", "openapi") == "mcp":
        return [
            str(item.get("name") or "")
            for item in (getattr(integration, "mcp_tools", None) or [])
            if isinstance(item, dict) and item.get("name")
        ]
    spec = getattr(integration, "openapi_spec", None)
    if not isinstance(spec, dict):
        return []
    return [item["operation_id"] for item in validate_openapi_spec(spec)]


def integration_write_operation_ids(integration) -> list[str]:
    """Identify mutating operations; these are never granted by default."""
    if is_github_oauth_integration(integration):
        return [
            item["operation_id"]
            for item in GITHUB_NATIVE_OPERATIONS
            if item["permission"] != "read"
        ]
    if is_google_workspace_oauth_integration(integration):
        return [
            item["operation_id"]
            for item in GOOGLE_WORKSPACE_NATIVE_OPERATIONS
            if item["permission"] != "read"
        ]
    builtin_operations = builtin_plugin_operations(integration)
    if builtin_operations is not None:
        return [
            item["operation_id"]
            for item in builtin_operations
            if item["permission"] != "read"
        ]
    if getattr(integration, "connector_type", "openapi") == "mcp":
        return [
            str(item.get("name") or "")
            for item in (getattr(integration, "mcp_tools", None) or [])
            if isinstance(item, dict)
            and item.get("name")
            and not mcp_tool_is_read_only(item)
        ]
    spec = getattr(integration, "openapi_spec", None)
    if not isinstance(spec, dict):
        return []
    return [
        item["operation_id"]
        for item in validate_openapi_spec(spec)
        if item["method"].lower() not in {"get", "head", "options"}
    ]


def integration_operation_details(integration) -> list[dict[str, str]]:
    """Describe every exposed operation and the permission class that controls it."""
    if is_github_oauth_integration(integration):
        return [dict(item) for item in GITHUB_NATIVE_OPERATIONS]
    if is_google_workspace_oauth_integration(integration):
        return [dict(item) for item in GOOGLE_WORKSPACE_NATIVE_OPERATIONS]
    builtin_operations = builtin_plugin_operations(integration)
    if builtin_operations is not None:
        return builtin_operations
    if getattr(integration, "connector_type", "openapi") == "mcp":
        details: list[dict[str, str]] = []
        for item in (getattr(integration, "mcp_tools", None) or []):
            if not isinstance(item, dict) or not item.get("name"):
                continue
            operation_id = str(item["name"])
            if mcp_tool_is_read_only(item):
                permission = "read"
            else:
                words = set(
                    re.findall(
                        r"[a-z0-9]+",
                        (operation_id + " " + str(item.get("description") or "")).lower(),
                    )
                )
                if words.intersection({"delete", "remove", "destroy", "revoke", "purge"}):
                    permission = "delete"
                elif words.intersection({"update", "edit", "modify", "change", "patch", "set"}):
                    permission = "update"
                else:
                    permission = "write"
            details.append({
                "operation_id": operation_id,
                "method": "MCP",
                "path": "",
                "summary": str(item.get("description") or operation_id)[:1200],
                "permission": permission,
            })
        return details

    spec = getattr(integration, "openapi_spec", None)
    if not isinstance(spec, dict):
        return []
    permission_by_method = {
        "GET": "read",
        "HEAD": "read",
        "OPTIONS": "read",
        "POST": "write",
        "PUT": "update",
        "PATCH": "update",
        "DELETE": "delete",
    }
    return [
        {
            "operation_id": item["operation_id"],
            "method": item["method"],
            "path": item["path"],
            "summary": item["summary"],
            "permission": permission_by_method.get(item["method"], "write"),
        }
        for item in validate_openapi_spec(spec)
    ]


async def ensure_workspace_agent_accesses(
    session: AsyncSession,
    integration,
) -> list[AgentIntegrationAccess]:
    """Share a connected service with every agent without granting critical writes.

    Read/basic capabilities are enabled by default. Write permissions remain
    empty unless a workspace owner explicitly grants them. Existing per-agent
    choices are preserved and pruned only when an operation disappears.
    """
    operations = integration_operation_ids(integration)
    write_operation_ids = integration_write_operation_ids(integration)
    write_operations = set(write_operation_ids)
    if not operations:
        return []

    agents = list((await session.scalars(select(Agent).order_by(Agent.id.asc()))).all())
    accesses = list((await session.scalars(
        select(AgentIntegrationAccess).where(
            AgentIntegrationAccess.integration_id == integration.id
        )
    )).all())
    by_agent = {item.agent_id: item for item in accesses}

    for agent in agents:
        access = by_agent.get(agent.id)
        if access is None:
            access = AgentIntegrationAccess(
                integration_id=integration.id,
                agent_id=agent.id,
                allowed_operations=operations,
                allowed_write_operations=[],
                allow_write=False,
                permissions_initialized=True,
            )
            session.add(access)
            by_agent[agent.id] = access
            continue

        previous_operations = set(access.allowed_operations or [])
        previous_write_operations = set(access.allowed_write_operations or [])
        if not getattr(access, "permissions_initialized", True) and not previous_operations:
            # The GitHub OAuth tool catalog was previously hidden. Its empty
            # grants were generated before owners could make a choice, so seed
            # the safe defaults once: reads on, every mutation off.
            access.allowed_operations = operations
            access.allowed_write_operations = []
            access.allow_write = False
        else:
            access.allowed_operations = (
                operations
                if "*" in previous_operations
                else [item for item in operations if item in previous_operations]
            )
            access.allowed_write_operations = (
                sorted(write_operations)
                if "*" in previous_write_operations
                else [item for item in write_operation_ids if item in previous_write_operations]
            )
        access.permissions_initialized = True

    await session.flush()
    return list(by_agent.values())

"""Shared defaults and checks for workspace-wide integration permissions."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Agent, AgentIntegrationAccess
from app.tooling import mcp_tool_is_read_only, validate_openapi_spec


def integration_operation_ids(integration) -> list[str]:
    """Return stable operation names for either supported connector type."""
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
    """Identify externally mutating operations; these are never granted by default."""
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
    write_operations = set(integration_write_operation_ids(integration))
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
                require_approval=True,
                enabled=True,
            )
            session.add(access)
            by_agent[agent.id] = access
            continue

        previous_operations = set(access.allowed_operations or [])
        access.allowed_operations = (
            operations
            if "*" in previous_operations
            else [item for item in operations if item in previous_operations]
        )
        previous_write_operations = set(access.allowed_write_operations or [])
        access.allowed_write_operations = (
            sorted(write_operations)
            if "*" in previous_write_operations
            else [item for item in integration_write_operation_ids(integration)
                  if item in previous_write_operations]
        )

    await session.flush()
    return list(by_agent.values())

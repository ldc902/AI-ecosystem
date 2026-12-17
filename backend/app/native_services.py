"""Auto-discovered registry for provider-backed native plugin services.

Add a module under app/native_plugins/ and register a NativeServiceDefinition.
The Tools inventory, operation permission catalogue, and runtime permission
guard discover the registration automatically; no frontend switch statement
or duplicate operation list is required.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
import pkgutil
import re
from types import SimpleNamespace
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import IntegrationConnection, Provider
from app.security import decrypt_secret


_PERMISSION_CLASSES = {"read", "generate", "write", "update", "delete"}
_SERVICE_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,119}$")


@dataclass(frozen=True)
class NativeServiceDefinition:
    integration_id: str
    name: str
    base_url: str
    provider_types: tuple[str, ...]
    supports: Callable[[Any], bool]
    operations: tuple[dict[str, str], ...]
    tool_operations: dict[str, str]


_NATIVE_SERVICE_REGISTRY: dict[str, NativeServiceDefinition] = {}
_NATIVE_PLUGINS_DISCOVERED = False


def register_native_service(service: NativeServiceDefinition) -> None:
    """Register a native plugin and validate its visible/enforced operations."""
    if not _SERVICE_ID_PATTERN.fullmatch(service.integration_id):
        raise ValueError("Native service integration_id must be a stable lowercase identifier.")
    if not service.name.strip() or not service.base_url.startswith("https://"):
        raise ValueError("Native services require a name and HTTPS API base URL.")
    if not service.provider_types or not callable(service.supports):
        raise ValueError("Native services must identify provider types and a credential validator.")

    operation_ids: set[str] = set()
    for operation in service.operations:
        operation_id = str(operation.get("operation_id") or "").strip()
        permission = str(operation.get("permission") or "").lower()
        if not operation_id or operation_id in operation_ids:
            raise ValueError("Native service operation IDs must be non-empty and unique.")
        if permission not in _PERMISSION_CLASSES:
            raise ValueError(
                f"Native service operation '{operation_id}' has an unsupported permission class."
            )
        if not str(operation.get("method") or "").strip():
            raise ValueError(f"Native service operation '{operation_id}' must include a method.")
        if not str(operation.get("summary") or "").strip():
            raise ValueError(f"Native service operation '{operation_id}' must include a summary.")
        operation_ids.add(operation_id)

    if not operation_ids:
        raise ValueError("Native services must register at least one operation.")
    for tool_name, operation_id in service.tool_operations.items():
        if not str(tool_name).strip() or operation_id not in operation_ids:
            raise ValueError(
                f"Native service tool '{tool_name}' must map to a registered operation."
            )

    existing = _NATIVE_SERVICE_REGISTRY.get(service.integration_id)
    if existing is not None:
        if existing != service:
            raise ValueError(
                f"Native service '{service.integration_id}' was registered more than once."
            )
        return
    _NATIVE_SERVICE_REGISTRY[service.integration_id] = service


def discover_native_services() -> tuple[NativeServiceDefinition, ...]:
    """Import every plugin module in app.native_plugins exactly once."""
    global _NATIVE_PLUGINS_DISCOVERED
    if not _NATIVE_PLUGINS_DISCOVERED:
        package = import_module("app.native_plugins")
        try:
            for module in sorted(
                pkgutil.iter_modules(package.__path__, package.__name__ + "."),
                key=lambda item: item.name,
            ):
                if module.name.rsplit(".", 1)[-1].startswith("_"):
                    continue
                import_module(module.name)
        except Exception:
            _NATIVE_PLUGINS_DISCOVERED = False
            raise
        _NATIVE_PLUGINS_DISCOVERED = True
    return tuple(
        _NATIVE_SERVICE_REGISTRY[key]
        for key in sorted(_NATIVE_SERVICE_REGISTRY)
    )


def builtin_service_operations(integration) -> list[dict[str, str]] | None:
    """Return operation metadata for a registered native service connection."""
    service = next(
        (
            item for item in discover_native_services()
            if item.integration_id == str(getattr(integration, "id", "") or "")
        ),
        None,
    )
    return [dict(operation) for operation in service.operations] if service else None


def native_service_tool_targets() -> dict[str, tuple[str, str, str, str]]:
    """Map native executor tool names to the same registered service permissions."""
    targets: dict[str, tuple[str, str, str, str]] = {}
    for service in discover_native_services():
        operations = {
            operation["operation_id"]: operation
            for operation in service.operations
        }
        for tool_name, operation_id in service.tool_operations.items():
            operation = operations[operation_id]
            if tool_name in targets:
                raise RuntimeError(
                    f"Native plugin tool '{tool_name}' is registered more than once."
                )
            targets[tool_name] = (
                service.integration_id,
                operation_id,
                service.name,
                operation.get("path", ""),
            )
    return targets


async def ensure_provider_tool_integrations(
    session: AsyncSession,
    provider_overrides: dict[str, Any] | None = None,
) -> list[IntegrationConnection]:
    """Synchronize every auto-discovered provider plugin into the Tools inventory.

    Each registered native plugin gets a card even before its credential exists.
    Provider keys remain in the providers table; synthetic integration rows never
    contain secrets. Only validated, enabled services are returned as executable.
    """
    services = discover_native_services()
    providers = list((await session.scalars(select(Provider))).all())
    providers_by_type = {
        str(item.provider_type or "").lower(): item for item in providers
    }
    active_integrations: list[IntegrationConnection] = []

    for service in services:
        provider = next(
            (
                providers_by_type.get(provider_type.lower())
                for provider_type in service.provider_types
                if providers_by_type.get(provider_type.lower()) is not None
            ),
            None,
        )
        integration = await session.get(
            IntegrationConnection, service.integration_id
        )
        # Do not create provider-backed cards in isolated workflows or empty
        # installations where neither the provider nor a prior service card exists.
        if provider is None and integration is None:
            continue

        eligible = False
        if provider is not None and provider.enabled:
            runtime_provider = None
            if provider_overrides is not None:
                runtime_provider = next(
                    (
                        provider_overrides.get(provider_type.lower())
                        for provider_type in service.provider_types
                        if provider_overrides.get(provider_type.lower()) is not None
                    ),
                    None,
                )
            elif provider.api_key_encrypted:
                try:
                    api_key = decrypt_secret(provider.api_key_encrypted)
                except (RuntimeError, ValueError, TypeError):
                    api_key = None
                if api_key:
                    runtime_provider = SimpleNamespace(
                        provider_type=provider.provider_type,
                        name=provider.name,
                        api_base=provider.api_base,
                        api_key=api_key,
                        enabled=provider.enabled,
                    )
            if runtime_provider is not None:
                try:
                    eligible = bool(service.supports(runtime_provider))
                except (ValueError, TypeError, RuntimeError):
                    eligible = False

        if integration is None:
            integration = IntegrationConnection(
                id=service.integration_id,
                name=service.name,
                base_url=service.base_url,
                connector_type="builtin",
                openapi_spec=None,
                auth_type="none",
                credential_header="Authorization",
                credential_prefix="Bearer ",
                allow_private_network=False,
                enabled=eligible,
                connection_status="connected" if eligible else "disconnected",
            )
            session.add(integration)
        else:
            integration.name = service.name
            integration.base_url = service.base_url
            integration.connector_type = "builtin"
            integration.openapi_spec = None
            integration.enabled = eligible
            integration.connection_status = (
                "connected" if eligible else "disconnected"
            )

        if eligible:
            active_integrations.append(integration)

    await session.flush()
    return active_integrations

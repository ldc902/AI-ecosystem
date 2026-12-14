"""Synchronize provider-backed native tools into the shared integration inventory."""

from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.fal_video import FAL_QUEUE_BASE_URL, supports_fal_video_generation
from app.models import IntegrationConnection, Provider
from app.openai_media import supports_openai_image_generation
from app.resend_email import RESEND_API_BASE_URL, supports_resend_email
from app.security import decrypt_secret


_PROVIDER_TOOL_SERVICES = (
    {
        "integration_id": "resend-email-sender",
        "provider_types": ("resend",),
        "name": "Resend email",
        "base_url": RESEND_API_BASE_URL,
        "supports": supports_resend_email,
    },
    {
        "integration_id": "fal-video-generator",
        "provider_types": ("fal", "fal_ai", "falai"),
        "name": "fal.ai Kling 4.0 video",
        "base_url": FAL_QUEUE_BASE_URL,
        "supports": supports_fal_video_generation,
    },
    {
        "integration_id": "openai-image-generator",
        "provider_types": ("openai",),
        "name": "OpenAI GPT Image",
        "base_url": "https://api.openai.com/v1",
        "supports": supports_openai_image_generation,
    },
)


async def ensure_provider_tool_integrations(
    session: AsyncSession,
) -> list[IntegrationConnection]:
    """Create or refresh native tool cards for supported provider-backed services.

    Provider credentials remain in the providers table. The synthetic
    IntegrationConnection rows contain no secrets; they provide stable IDs
    for per-agent grants and the shared Tools inventory.
    """
    providers = list((await session.scalars(select(Provider))).all())
    providers_by_type = {str(item.provider_type or "").lower(): item for item in providers}
    active_integrations: list[IntegrationConnection] = []

    for service in _PROVIDER_TOOL_SERVICES:
        provider = next(
            (
                providers_by_type.get(provider_type)
                for provider_type in service["provider_types"]
                if providers_by_type.get(provider_type) is not None
            ),
            None,
        )
        eligible = False
        if provider is not None and provider.enabled and provider.api_key_encrypted:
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
                eligible = bool(service["supports"](runtime_provider))

        integration = await session.get(
            IntegrationConnection, service["integration_id"]
        )
        if integration is None:
            integration = IntegrationConnection(
                id=service["integration_id"],
                name=service["name"],
                base_url=service["base_url"],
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
            integration.name = service["name"]
            integration.base_url = service["base_url"]
            integration.connector_type = "builtin"
            integration.openapi_spec = None
            integration.enabled = eligible
            integration.connection_status = "connected" if eligible else "disconnected"

        if eligible:
            active_integrations.append(integration)

    await session.flush()
    return active_integrations

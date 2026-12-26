import asyncio
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.native_services as native_services
from app.models import Base, IntegrationConnection, Provider
from app.native_services import (
    NativeServiceDefinition,
    discover_native_services,
    ensure_provider_tool_integrations,
    native_service_tool_targets,
)


def test_native_plugin_modules_are_discovered_and_share_one_operation_registry():
    services = discover_native_services()
    service_ids = {service.integration_id for service in services}

    assert service_ids == {
        "resend-email-sender",
        "fal-video-generator",
        "openai-image-generator",
    }
    assert native_service_tool_targets() == {
        "send_workspace_email": (
            "resend-email-sender",
            "send_workspace_email",
            "Resend email",
            "/emails",
        ),
        "generate_workspace_video": (
            "fal-video-generator",
            "generate_workspace_video",
            "fal.ai Kling 4.0 video",
            "/kling/v4/text-to-video",
        ),
        "edit_workspace_image": (
            "openai-image-generator",
            "edit_workspace_image",
            "OpenAI GPT Image",
            "/v1/images/edits",
        ),
        "generate_workspace_image": (
            "openai-image-generator",
            "generate_workspace_image",
            "OpenAI GPT Image",
            "/v1/images/generations",
        ),
        "generate_workspace_animation": (
            "openai-image-generator",
            "generate_workspace_animation",
            "OpenAI GPT Image",
            "/v1/images/generations",
        ),
    }


def test_registering_a_new_native_plugin_automatically_exposes_its_service_and_tool():
    service = NativeServiceDefinition(
        integration_id="example-future-plugin",
        name="Example future plugin",
        base_url="https://api.example.com",
        provider_types=("example_provider",),
        supports=lambda provider: bool(provider.api_key),
        operations=(
            {
                "operation_id": "create_example",
                "method": "POST",
                "path": "/examples",
                "summary": "Create an example record",
                "permission": "write",
            },
        ),
        tool_operations={"create_example_tool": "create_example"},
    )

    native_services.register_native_service(service)
    try:
        integration = SimpleNamespace(
            id="example-future-plugin",
            connector_type="builtin",
        )
        assert native_services.builtin_service_operations(integration) == [
            {
                "operation_id": "create_example",
                "method": "POST",
                "path": "/examples",
                "summary": "Create an example record",
                "permission": "write",
            }
        ]
        assert native_services.native_service_tool_targets()["create_example_tool"] == (
            "example-future-plugin",
            "create_example",
            "Example future plugin",
            "/examples",
        )
    finally:
        native_services._NATIVE_SERVICE_REGISTRY.pop(
            "example-future-plugin", None
        )


def test_provider_backed_services_are_listed_even_before_credentials_are_configured():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                session.add_all([
                    Provider(
                        id="openai-provider",
                        provider_type="openai",
                        name="OpenAI",
                        api_base="https://api.openai.com/v1",
                        enabled=True,
                    ),
                    Provider(
                        id="fal-provider",
                        provider_type="fal",
                        name="fal.ai",
                        api_base="https://queue.fal.run",
                        enabled=True,
                    ),
                    Provider(
                        id="resend-provider",
                        provider_type="resend",
                        name="Resend",
                        api_base="https://api.resend.com",
                        enabled=True,
                    ),
                ])
                await session.flush()
                active = await ensure_provider_tool_integrations(session)
                assert active == []

                expected_ids = {
                    service.integration_id
                    for service in discover_native_services()
                }
                rows = list((await session.scalars(
                    select(IntegrationConnection).order_by(IntegrationConnection.id.asc())
                )).all())
                assert {item.id for item in rows} == expected_ids
                assert all(item.connector_type == "builtin" for item in rows)
                assert all(item.enabled is False for item in rows)
                assert all(item.openapi_spec is None for item in rows)
        finally:
            await engine.dispose()

    asyncio.run(run())

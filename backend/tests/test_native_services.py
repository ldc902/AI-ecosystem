import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Base, IntegrationConnection
from app.native_services import ensure_provider_tool_integrations


def test_provider_backed_services_are_listed_even_before_credentials_are_configured():
    async def run():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as session:
                active = await ensure_provider_tool_integrations(session)
                assert active == []

                rows = list((await session.scalars(
                    select(IntegrationConnection).order_by(IntegrationConnection.id.asc())
                )).all())
                assert {item.id for item in rows} == {
                    "resend-email-sender",
                    "fal-video-generator",
                    "openai-image-generator",
                }
                assert all(item.connector_type == "builtin" for item in rows)
                assert all(item.enabled is False for item in rows)
                assert all(item.openapi_spec is None for item in rows)
        finally:
            await engine.dispose()

    asyncio.run(run())

"""Live PostgreSQL concurrency coverage for agent-private repository provisioning.

The regular unit suite uses SQLite for speed. CI supplies CI_POSTGRES_ADMIN_URL
so this test can create an isolated database and exercise PostgreSQL's actual
unique-index and transaction behavior with two independent connections.
"""
import asyncio
import os
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent_repository import get_or_create_agent_private_repository
from app.models import Agent, Base, WorkspaceRepository


@pytest.mark.skipif(
    not os.environ.get("CI_POSTGRES_ADMIN_URL"),
    reason="CI_POSTGRES_ADMIN_URL is required for live PostgreSQL concurrency coverage.",
)
def test_private_repository_first_use_recovers_live_postgres_unique_insert_race():
    async def scenario():
        admin_url = make_url(os.environ["CI_POSTGRES_ADMIN_URL"])
        database_name = "private_repo_race_" + uuid4().hex

        async def connect(database: str):
            return await asyncpg.connect(
                host=admin_url.host or "127.0.0.1",
                port=admin_url.port or 5432,
                user=admin_url.username or "postgres",
                password=admin_url.password,
                database=database,
                command_timeout=10,
            )

        admin = await connect("postgres")
        try:
            await admin.execute(f'CREATE DATABASE "{database_name}"')
        finally:
            await admin.close()

        database_url = admin_url.set(
            drivername="postgresql+asyncpg",
            database=database_name,
        )
        engine = create_async_engine(
            database_url,
            pool_size=4,
            max_overflow=2,
            pool_pre_ping=True,
        )
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)

            sessions = async_sessionmaker(engine, expire_on_commit=False)
            agent_id = str(uuid4())
            async with sessions() as session:
                session.add(Agent(
                    id=agent_id,
                    name="PostgreSQL private-repository race agent",
                    query="Maintain private working files for this agent.",
                    model="openai/gpt-4o-mini",
                    system_prompt="Keep private working files isolated to this agent.",
                    web_research_enabled=False,
                    max_research_searches=1,
                    research_instructions="",
                ))
                await session.commit()

            first_repository = None
            second_repository = None
            contender_task = None
            async with sessions() as first_session:
                async with sessions() as contender_session:
                    try:
                        # Keep the winning insert uncommitted. Under READ
                        # COMMITTED, the second transaction cannot see it and
                        # must attempt the same unique owner insert.
                        first_repository = await get_or_create_agent_private_repository(
                            first_session,
                            agent_id=agent_id,
                        )
                        contender_task = asyncio.create_task(
                            get_or_create_agent_private_repository(
                                contender_session,
                                agent_id=agent_id,
                            )
                        )

                        observer = await connect(database_name)
                        try:
                            observed_lock_wait = False
                            for _ in range(300):
                                observed_lock_wait = await observer.fetchval(
                                    """
                                    SELECT EXISTS (
                                        SELECT 1
                                        FROM pg_stat_activity
                                        WHERE datname = $1
                                          AND pid <> pg_backend_pid()
                                          AND state = 'active'
                                          AND wait_event_type = 'Lock'
                                          AND query ILIKE '%workspace_repositories%'
                                    )
                                    """,
                                    database_name,
                                )
                                if observed_lock_wait:
                                    break
                                await asyncio.sleep(0.01)
                        finally:
                            await observer.close()

                        assert observed_lock_wait, (
                            "The competing transaction never reached a PostgreSQL "
                            "lock wait on workspace_repositories."
                        )

                        await first_session.commit()
                        second_repository = await asyncio.wait_for(
                            contender_task,
                            timeout=10,
                        )
                        # The savepoint rollback must leave the caller's wider
                        # transaction usable after the unique conflict.
                        value = await contender_session.scalar(text("SELECT 1"))
                        assert value == 1
                        await contender_session.commit()
                    finally:
                        if contender_task is not None and not contender_task.done():
                            contender_task.cancel()
                            await asyncio.gather(
                                contender_task,
                                return_exceptions=True,
                            )
                        await contender_session.rollback()
                        await first_session.rollback()

            assert first_repository is not None
            assert second_repository is not None
            assert second_repository.id == first_repository.id
            assert second_repository.owner_agent_id == agent_id
            assert second_repository.scope == "agent"

            async with sessions() as session:
                repositories = list((await session.scalars(
                    select(WorkspaceRepository).where(
                        WorkspaceRepository.scope == "agent",
                        WorkspaceRepository.owner_agent_id == agent_id,
                    )
                )).all())
                assert len(repositories) == 1
                assert repositories[0].id == first_repository.id
                assert repositories[0].agent_ids == [agent_id]
        finally:
            await engine.dispose()
            admin = await connect("postgres")
            try:
                await admin.execute(f'DROP DATABASE IF EXISTS "{database_name}"')
            finally:
                await admin.close()

    asyncio.run(scenario())

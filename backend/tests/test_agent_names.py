import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, Base
from app.schemas import AgentCreate, AgentUpdate


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _agent_payload(name: str) -> AgentCreate:
    return AgentCreate(
        name=name,
        role="Research",
        description="",
        query="Investigate the task.",
        model="openai/test-model",
        system_prompt="You are a careful research agent.",
    )


def _stored_agent(agent_id: str, name: str) -> Agent:
    return Agent(
        id=agent_id,
        name=name,
        role="Research",
        description="",
        query="Investigate the task.",
        model="openai/test-model",
        system_prompt="You are a careful research agent.",
        max_tokens=512,
        enabled=True,
    )


def test_agent_names_are_unique_when_creating_and_renaming(monkeypatch):
    async def no_provider_check(_model, _session):
        return None

    monkeypatch.setattr(main, "require_provider_for_model", no_provider_check)

    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            first = await main.create_agent(_agent_payload("Market Analyst"), session)
            assert first.name == "Market Analyst"
            # A stale client may still submit the removed field; it is ignored
            # and the legacy database column remains blank for new records.
            stored_role = await session.scalar(
                select(Agent.role).where(Agent.id == first.id)
            )
            assert stored_role == ""

            with pytest.raises(HTTPException) as duplicate_create:
                await main.create_agent(_agent_payload(" market   analyst "), session)
            assert duplicate_create.value.status_code == 409
            assert "already exists" in duplicate_create.value.detail

            second = await main.create_agent(_agent_payload("Content Writer"), session)
            with pytest.raises(HTTPException) as duplicate_update:
                await main.update_agent(second.id, AgentUpdate(name="MARKET ANALYST"), session)
            assert duplicate_update.value.status_code == 409

            unchanged_name = await main.update_agent(first.id, AgentUpdate(name=" market analyst "), session)
            assert unchanged_name.name == "market analyst"
            saved_names = list((await session.scalars(select(Agent.name).order_by(Agent.name))).all())
            assert saved_names == ["Content Writer", "market analyst"]

        await engine.dispose()

    asyncio.run(scenario())


def test_database_index_rejects_case_insensitive_duplicate_agent_names():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                _stored_agent("agent-one", "Research Agent"),
                _stored_agent("agent-two", "research agent"),
            ])
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

        await engine.dispose()

    asyncio.run(scenario())

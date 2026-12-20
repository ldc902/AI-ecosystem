import asyncio

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent_core import load_agent_memory, load_workflow_memory, remember_agent_turn, search_workflow_memory
from app.models import Agent, Base, RunRecord
from app.schemas import RunCreate


def test_run_create_accepts_and_normalizes_session_identifiers():
    request = RunCreate(agent_ids=["agent-a"], session_id="  current-flow:01  ")
    assert request.session_id == "current-flow:01"
    with pytest.raises(ValidationError):
        RunCreate(agent_ids=["agent-a"], session_id="not a valid session")


def test_agent_and_workflow_memory_are_isolated_by_session():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(Agent(
                id="agent-a", name="Session-aware agent", role="", description="", query="",
                model="openai/gpt-test", system_prompt="You are a session-aware test agent.",
                max_tokens=512, enabled=True,
            ))
            session.add_all([
                RunRecord(id="run-alpha", prompt="Alpha session task", strategy="workflow", status="completed", result="alpha result"),
                RunRecord(id="run-beta", prompt="Beta session task", strategy="workflow", status="completed", result="beta result"),
            ])
            await session.flush()
            await remember_agent_turn(
                session, agent_id="agent-a", run_id="run-alpha", session_id="session-alpha",
                task="Alpha session task", context=[("Plan", "Build alpha capability")],
                response="ALPHA_SESSION_PRIVATE_RESULT", status="completed",
            )
            await remember_agent_turn(
                session, agent_id="agent-a", run_id="run-beta", session_id="session-beta",
                task="Beta session task", context=[("Plan", "Build beta capability")],
                response="BETA_SESSION_PRIVATE_RESULT", status="completed",
            )
            await session.commit()

            alpha_private = await load_agent_memory(session, agent_id="agent-a", session_id="session-alpha", query="alpha capability")
            beta_private = await load_agent_memory(session, agent_id="agent-a", session_id="session-beta", query="beta capability")
            assert "ALPHA_SESSION_PRIVATE_RESULT" in alpha_private
            assert "BETA_SESSION_PRIVATE_RESULT" not in alpha_private
            assert "BETA_SESSION_PRIVATE_RESULT" in beta_private
            assert "ALPHA_SESSION_PRIVATE_RESULT" not in beta_private

            alpha_shared = await load_workflow_memory(
                session, workflow_id="workspace", agent_ids=["agent-a"],
                session_id="session-alpha", query="alpha capability",
            )
            assert "ALPHA_SESSION_PRIVATE_RESULT" in alpha_shared
            assert "BETA_SESSION_PRIVATE_RESULT" not in alpha_shared

            searched = await search_workflow_memory(
                session, workflow_id="workspace", agent_ids=["agent-a"],
                session_id="session-alpha", query="alpha",
            )
            assert searched["searched_entries"] == 1
            assert searched["match_count"] == 1
            assert searched["matches"][0]["outcome"] == "ALPHA_SESSION_PRIVATE_RESULT"

            legacy_private = await load_agent_memory(session, agent_id="agent-a", query="session capability")
            assert "ALPHA_SESSION_PRIVATE_RESULT" in legacy_private
            assert "BETA_SESSION_PRIVATE_RESULT" in legacy_private
        await engine.dispose()
    asyncio.run(scenario())

import asyncio

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, Base, RunRecord
from app.schemas import WorkflowSessionCreate, WorkflowSessionUpdate


def test_workflow_session_create_update_list_and_archive():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            created = await main.create_workflow_session(
                WorkflowSessionCreate(id="saved-session-1", name="Research flow"),
                session,
            )
            assert created.id == "saved-session-1"
            assert created.name == "Research flow"
            assert created.run_count == 0

            renamed = await main.update_workflow_session(
                "saved-session-1",
                WorkflowSessionUpdate(name="Long-running research"),
                session,
            )
            assert renamed.name == "Long-running research"

            listed = await main.list_workflow_sessions(limit=20, session=session)
            assert [item.id for item in listed] == ["saved-session-1"]

            archived = await main.update_workflow_session(
                "saved-session-1",
                WorkflowSessionUpdate(archived=True),
                session,
            )
            assert archived.archived is True
            assert await main.list_workflow_sessions(limit=20, session=session) == []
            all_items = await main.list_workflow_sessions(
                limit=20, include_archived=True, session=session
            )
            assert len(all_items) == 1

            with pytest.raises(HTTPException) as duplicate:
                await main.create_workflow_session(
                    WorkflowSessionCreate(id="saved-session-1", name="Duplicate"),
                    session,
                )
            assert duplicate.value.status_code == 409

        await engine.dispose()

    asyncio.run(scenario())


def test_queue_touch_updates_session_name_participants_and_activity():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(Agent(
                id="agent-a", name="Builder", role="", description="", query="",
                model="openai/gpt-test", system_prompt="You are a builder.",
                max_tokens=512, enabled=True,
            ))
            session.add_all([
                RunRecord(id="run-1", prompt="First", strategy="workflow", status="queued"),
                RunRecord(id="run-2", prompt="Second", strategy="workflow", status="queued"),
            ])
            await session.flush()
            item = await main._touch_workflow_session(
                session,
                session_id="builder-session",
                prompt="  Build a durable capability and verify it  ",
                agent_ids=["agent-a"],
                run_id="run-1",
            )
            assert item is not None
            assert item.name == "Build a durable capability and verify it"
            assert item.agent_ids == ["agent-a"]
            assert item.run_count == 1
            assert item.last_run_id == "run-1"
            first_activity = item.last_run_at

            await main._touch_workflow_session(
                session,
                session_id="builder-session",
                prompt="Continue the implementation",
                agent_ids=["agent-b", "agent-a"],
                run_id="run-2",
            )
            assert item.name == "Build a durable capability and verify it"
            assert item.agent_ids == ["agent-a", "agent-b"]
            assert item.run_count == 2
            assert item.last_run_id == "run-2"
            assert item.last_run_at >= first_activity

        await engine.dispose()

    asyncio.run(scenario())

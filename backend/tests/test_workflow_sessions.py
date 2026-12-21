import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import Agent, Base, RunRecord, WorkflowSession
from app.orchestrator import AgentOrchestrator
from app.schemas import RunCreate
from app.schemas import RunOut, WorkflowSessionCreate, WorkflowSessionUpdate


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


def test_workflow_session_get_by_id_includes_archived_and_returns_404_for_missing():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            created = await main.create_workflow_session(
                WorkflowSessionCreate(id="income-review-session", name="Income review"),
                session,
            )
            assert created.id == "income-review-session"

            archived = await main.update_workflow_session(
                "income-review-session",
                WorkflowSessionUpdate(archived=True),
                session,
            )
            assert archived.archived is True

            fetched = await main.get_workflow_session("income-review-session", session)
            assert fetched.id == "income-review-session"
            assert fetched.archived is True

            with pytest.raises(HTTPException) as missing:
                await main.get_workflow_session("missing-income-review-session", session)
            assert missing.value.status_code == 404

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


def test_workflow_session_run_history_is_scoped_ordered_and_bounded():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            await main.create_workflow_session(
                WorkflowSessionCreate(id="history-session", name="History"),
                session,
            )
            now = datetime.now(timezone.utc)
            session.add_all([
                RunRecord(
                    id="history-old", session_id="history-session",
                    prompt="Older task", strategy="workflow", status="completed",
                    created_at=now - timedelta(minutes=2),
                ),
                RunRecord(
                    id="history-new", session_id="history-session",
                    prompt="Newer task", strategy="workflow", status="running",
                    created_at=now - timedelta(minutes=1),
                ),
                RunRecord(
                    id="other-session-run", session_id="another-session",
                    prompt="Other session", strategy="workflow",
                    status="completed", created_at=now,
                ),
            ])
            await session.commit()

            history = await main.list_workflow_session_runs(
                "history-session", limit=10, session=session
            )
            assert [run.id for run in history] == ["history-new", "history-old"]
            assert {run.session_id for run in history} == {"history-session"}
            serialized = RunOut.model_validate(history[0])
            assert serialized.session_id == "history-session"

            bounded = await main.list_workflow_session_runs(
                "history-session", limit=1, session=session
            )
            assert [run.id for run in bounded] == ["history-new"]

            with pytest.raises(HTTPException) as missing:
                await main.list_workflow_session_runs(
                    "missing-session", limit=10, session=session
                )
            assert missing.value.status_code == 404

        await engine.dispose()

    asyncio.run(scenario())


def _session_handoff(run_id: str, source_agent_id: str, response: str) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "version": 1,
        "handoff_id": f"{run_id}:{source_agent_id}:v1",
        "run_id": run_id,
        "source_agent_id": source_agent_id,
        "source_agent_name": f"{source_agent_id} researcher",
        "recipient_agent_ids": ["agent-next"],
        "query": "Investigate the next milestone.",
        "context": [
            {"kind": "execution_plan", "content": "Validate the milestone assumptions."}
        ],
        "response": response,
        "memory": "Retain the verified milestone evidence.",
        "rendered": "Prompt-only rendering is intentionally omitted.",
        "created_at": now.isoformat(),
    }


def test_workflow_session_handoff_history_is_scoped_ordered_and_bounded():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            await main.create_workflow_session(
                WorkflowSessionCreate(id="handoff-session-a", name="Research project"),
                session,
            )
            await main.create_workflow_session(
                WorkflowSessionCreate(id="handoff-session-b", name="Separate project"),
                session,
            )
            now = datetime.now(timezone.utc)
            session.add_all([
                RunRecord(
                    id="handoff-run-old",
                    session_id="handoff-session-a",
                    prompt="Earlier milestone research",
                    strategy="workflow",
                    status="completed",
                    workflow_handoffs={
                        "agent-old": _session_handoff(
                            "handoff-run-old", "agent-old", "Earlier verified finding."
                        )
                    },
                    created_at=now - timedelta(minutes=2),
                ),
                RunRecord(
                    id="handoff-run-new",
                    session_id="handoff-session-a",
                    prompt="Latest milestone research",
                    strategy="workflow",
                    status="completed",
                    workflow_handoffs={
                        "agent-new": _session_handoff(
                            "handoff-run-new", "agent-new", "Latest verified finding."
                        )
                    },
                    created_at=now - timedelta(minutes=1),
                ),
                RunRecord(
                    id="handoff-run-other",
                    session_id="handoff-session-b",
                    prompt="A different project's work",
                    strategy="workflow",
                    status="completed",
                    workflow_handoffs={
                        "agent-other": _session_handoff(
                            "handoff-run-other", "agent-other", "Private to another session."
                        )
                    },
                    created_at=now,
                ),
            ])
            await session.commit()

            history = await main.list_workflow_session_handoffs(
                "handoff-session-a", limit=10, session=session
            )
            assert [item.run_id for item in history] == [
                "handoff-run-new", "handoff-run-old"
            ]
            assert all(item.handoff.run_id == item.run_id for item in history)
            assert all(
                item.handoff.source_agent_id != "agent-other"
                for item in history
            )
            assert "Latest verified finding." in history[0].handoff.response
            assert not hasattr(history[0].handoff, "rendered")

            bounded = await main.list_workflow_session_handoffs(
                "handoff-session-a", limit=1, session=session
            )
            assert len(bounded) == 1
            assert bounded[0].run_id == "handoff-run-new"

            with pytest.raises(HTTPException) as missing:
                await main.list_workflow_session_handoffs(
                    "unknown-session", limit=10, session=session
                )
            assert missing.value.status_code == 404

        await engine.dispose()

    asyncio.run(scenario())

def test_independent_agent_run_queues_a_fresh_query_without_editing_agent_defaults(monkeypatch):
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        invocation_query = (
            "Research the market for a Vietnamese language-learning game, "
            "build an initial business strategy, and identify a testable revenue model."
        )
        agent = Agent(
            id="standalone-agent",
            name="Independent executor",
            role="",
            description="General-purpose agent",
            query="",
            model="stub/independent-model",
            system_prompt="Execute the assigned task using the available authorized capabilities.",
            max_tokens=1024,
            node_type="specialist",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
            enabled=True,
            config={"agent": ""},
        )
        monkeypatch.setattr(main, "schedule_queued_run", lambda run_id, payload: None)

        async with sessions() as session:
            session.add(agent)
            await session.commit()

            queued = await main.start_independent_agent_run(
                "standalone-agent",
                main.IndependentAgentRunCreate(
                    query=invocation_query,
                    session_id="standalone-session",
                    operating_mode="unsupervised",
                ),
                session,
            )

            assert queued.status == "queued"
            assert queued.prompt == invocation_query
            saved_request = queued.execution_state["request"]
            assert saved_request["agent_ids"] == ["standalone-agent"]
            assert saved_request["connections"] == []
            assert saved_request["agent_queries"] == {
                "standalone-agent": invocation_query
            }
            # The orchestrator may detach the loaded agent while applying
            # its immutable runtime snapshot. Reload persisted state instead of
            # refreshing a possibly detached ORM instance.
            persisted_agent = await session.get(Agent, "standalone-agent")
            assert persisted_agent is not None
            assert persisted_agent.query == ""

            workflow_session = await session.get(WorkflowSession, "standalone-session")
            assert workflow_session is not None
            assert workflow_session.agent_ids == ["standalone-agent"]
            assert workflow_session.run_count == 1
            assert workflow_session.last_run_id == queued.id

        await engine.dispose()

    asyncio.run(scenario())


def test_standalone_agent_run_carries_private_session_memory_into_the_next_invocation(monkeypatch):
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        class SessionMemoryLLM:
            def __init__(self):
                self.calls = []

            async def complete(self, agent, provider, prompt, context=None, **kwargs):
                self.calls.append({
                    "agent_id": agent.id,
                    "prompt": prompt,
                    "context": list(context or []),
                })
                if len(self.calls) == 1:
                    return "Persisted first result: validated monetization baseline is 0.8."
                return "Second deliverable incorporates the prior session result."

        llm = SessionMemoryLLM()
        monkeypatch.setattr(main, "schedule_queued_run", lambda run_id, payload: None)
        agent = Agent(
            id="memory-agent",
            name="Session-memory executor",
            role="",
            description="General-purpose agent",
            query="",
            model="stub/session-memory-model",
            system_prompt="Execute the assigned task using authorized capabilities.",
            max_tokens=1024,
            node_type="specialist",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
            enabled=True,
            config={"agent": ""},
        )

        async with sessions() as session:
            session.add(agent)
            await session.commit()

            async def invoke(query):
                queued = await main.start_independent_agent_run(
                    "memory-agent",
                    main.IndependentAgentRunCreate(
                        query=query,
                        session_id="continuity-session",
                        operating_mode="unsupervised",
                        allow_auto_spawn=False,
                    ),
                    session,
                )
                saved_request = RunCreate.model_validate(
                    queued.execution_state["request"]
                )
                completed = await AgentOrchestrator(llm).execute(
                    session,
                    saved_request,
                    queued_run_id=queued.id,
                )
                return queued, completed

            first_query = "Assess the market and establish a measurable revenue baseline."
            second_query = "Build the next strategy using the earlier revenue baseline."
            first_queued, first_run = await invoke(first_query)
            second_queued, second_run = await invoke(second_query)

            assert first_run.status == "completed"
            assert first_run.prompt == first_query
            assert first_run.session_id == "continuity-session"
            assert second_run.status == "completed"
            assert second_run.prompt == second_query
            assert second_run.session_id == "continuity-session"
            assert [call["prompt"] for call in llm.calls] == [
                first_query,
                second_query,
            ]
            second_context = "\n".join(
                value for _, value in llm.calls[1]["context"]
            )
            assert "Private working memory from this session" in second_context
            assert "Persisted first result: validated monetization baseline is 0.8." in second_context
            assert "Mandatory pre-action analysis and execution plan" in second_context

            # Runtime snapshot application may detach the original ORM
            # object, so assert the durable saved query from a fresh lookup.
            persisted_agent = await session.get(Agent, "memory-agent")
            assert persisted_agent is not None
            assert persisted_agent.query == ""
            workflow_session = await session.get(
                WorkflowSession, "continuity-session"
            )
            assert workflow_session is not None
            assert workflow_session.agent_ids == ["memory-agent"]
            assert workflow_session.run_count == 2
            assert workflow_session.last_run_id == second_queued.id
            assert first_queued.id != second_queued.id

        await engine.dispose()

    asyncio.run(scenario())

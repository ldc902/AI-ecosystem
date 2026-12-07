import asyncio
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Agent, Base, RunRecord
from app.orchestrator import AgentOrchestrator
from app.schemas import RunCreate


class StubLLM:
    def __init__(self, fail_synthesis: bool = False):
        self.calls = []
        self.fail_synthesis = fail_synthesis

    async def complete(
        self,
        agent,
        provider,
        prompt,
        context=None,
        max_tokens=1200,
        system_prompt_override=None,
    ):
        self.calls.append(
            {
                "agent": agent.name,
                "context": context or [],
                "is_synthesis": system_prompt_override is not None,
            }
        )
        if self.fail_synthesis and system_prompt_override is not None:
            raise RuntimeError("Synthesis provider failed.")
        return f"Answer from {agent.name}"


def _create_agents():
    return [
        Agent(
            id="agent-1",
            name="Researcher",
            role="Research",
            model="stub/research-model",
            system_prompt="You are a careful researcher.",
            created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
        ),
        Agent(
            id="agent-2",
            name="Reviewer",
            role="Review",
            model="stub/review-model",
            system_prompt="You are a critical reviewer.",
            created_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
        ),
    ]


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_sequential_passes_previous_outputs_as_context():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(prompt="Review the proposal", strategy="sequential", agent_ids=["agent-1", "agent-2"]),
            )
            assert run.status == "completed"
            assert run.result == "Answer from Reviewer"
            assert llm.calls[1]["context"] == [("Researcher", "Answer from Researcher")]
            assert len(run.steps) == 2
            reviewer_step = next(step for step in run.steps if step.agent_name == "Reviewer")
            assert "Prior context from: Researcher" in reviewer_step.input_summary
        await engine.dispose()

    asyncio.run(scenario())



def test_parallel_agents_do_not_receive_each_others_outputs():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    prompt="Compare the proposal",
                    strategy="parallel",
                    agent_ids=["agent-1", "agent-2"],
                ),
            )
            assert run.status == "completed"
            assert [call["context"] for call in llm.calls] == [[], []]
        await engine.dispose()

    asyncio.run(scenario())

def test_requested_agent_order_is_preserved_for_sequential_runs():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(
                    prompt="Review the proposal",
                    strategy="sequential",
                    agent_ids=["agent-2", "agent-1"],
                ),
            )
            assert [call["agent"] for call in llm.calls] == ["Reviewer", "Researcher"]
            assert run.result == "Answer from Researcher"
        await engine.dispose()

    asyncio.run(scenario())


def test_consensus_keeps_independent_answers_if_synthesis_fails():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        llm = StubLLM(fail_synthesis=True)
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            run = await AgentOrchestrator(llm).execute(
                session,
                RunCreate(prompt="Compare the options", strategy="consensus", agent_ids=["agent-1", "agent-2"]),
            )
            assert run.status == "partial"
            assert "Answer from Researcher" in run.result
            assert "Answer from Reviewer" in run.result
            assert llm.calls[-1]["context"] == [("Researcher", "Answer from Researcher"), ("Reviewer", "Answer from Reviewer")]
            assert any(step.status == "failed" for step in run.steps)
        await engine.dispose()

    asyncio.run(scenario())


def test_cancelled_run_is_marked_terminal_instead_of_stuck_running():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        class BlockingLLM:
            def __init__(self):
                self.started = asyncio.Event()

            async def complete(self, **kwargs):
                self.started.set()
                await asyncio.Future()

        llm = BlockingLLM()
        async with sessions() as session:
            session.add_all(_create_agents())
            await session.commit()
            task = asyncio.create_task(
                AgentOrchestrator(llm).execute(
                    session,
                    RunCreate(prompt="Do a slow task", strategy="parallel", agent_ids=["agent-1"]),
                )
            )
            await llm.started.wait()
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError("The execution task should propagate cancellation.")

            run = await session.scalar(select(RunRecord))
            assert run is not None
            assert run.status == "cancelled"
            assert run.completed_at is not None
        await engine.dispose()

    asyncio.run(scenario())

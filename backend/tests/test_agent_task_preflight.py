import asyncio

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import agent_task_preflight
from app.agent_planning import build_fallback_task_plan, extract_acceptance_criteria
from app.models import Agent, Base, Provider, WorkspaceAgentConfiguration


class RecordingTaskLLM:
    def __init__(
        self,
        *,
        plan_mode="valid",
        execution_mode="valid",
        verification_mode="valid",
    ):
        self.plan_mode = plan_mode
        self.execution_mode = execution_mode
        self.verification_mode = verification_mode
        self.calls = []

    async def plan_task(self, **kwargs):
        self.calls.append(("plan_task", kwargs))
        if self.plan_mode == "raise":
            raise RuntimeError("provider error with sensitive details")
        if self.plan_mode == "invalid":
            return "This is not a complete plan."
        return build_fallback_task_plan(kwargs["prompt"])

    async def complete(self, **kwargs):
        self.calls.append(("complete", kwargs))
        if self.execution_mode == "raise":
            raise RuntimeError("execution provider error with sensitive details")
        if self.execution_mode == "empty":
            return ""
        return (
            "1. Confirm the task and acceptance criteria are recorded.\n"
            "2. Inspect the actual files and execution trace.\n"
            "3. Run the required checks and capture their results.\n"
            "4. Confirm every required criterion has supporting evidence.\n"
            "5. Report verified, incomplete, and blocked outcomes separately."
        )

    async def verify_task_result(self, **kwargs):
        self.calls.append(("verify_task_result", kwargs))
        criteria = extract_acceptance_criteria(kwargs["task_plan"])
        if self.verification_mode == "raise":
            raise RuntimeError("verification provider error")
        if self.verification_mode == "omit":
            criteria = criteria[:-1]
        return {
            "verified": True,
            "decision": "VERIFIED",
            "summary": "The supplied candidate meets the stated checklist criteria.",
            "checks": [
                {
                    "criterion": criterion,
                    "status": "VERIFIED",
                    "evidence": "The candidate output contains the requested checklist content.",
                }
                for criterion in criteria
            ],
            "blockers": [],
        }


def _agent():
    return Agent(
        id="task-preflight-agent",
        name="Task Preflight Agent",
        role="",
        description="General-purpose preflight test agent",
        query="",
        model="ollama/qwen3:1.7b",
        system_prompt="Complete the task and report evidence.",
        max_tokens=1200,
        enabled=True,
    )


def _provider():
    return Provider(
        provider_type="ollama",
        name="Local Ollama",
        api_base="http://ollama:11434",
        api_key_encrypted=None,
        enabled=True,
    )


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    return engine, sessions


def test_agent_task_preflight_runs_plan_execute_verify_without_database_writes(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        llm = RecordingTaskLLM()
        async with sessions() as session:
            session.add_all([
                _agent(),
                _provider(),
                WorkspaceAgentConfiguration(
                    id="workspace",
                    common_context="Shared workspace quality and safety context.",
                ),
            ])
            await session.commit()
            before_agents = await session.scalar(select(func.count(Agent.id)))
            before_providers = await session.scalar(select(func.count(Provider.id)))

            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=llm,
            )

            after_agents = await session.scalar(select(func.count(Agent.id)))
            after_providers = await session.scalar(select(func.count(Provider.id)))
            assert result["status"] == "passed"
            assert result["planning_status"] == "passed"
            assert result["execution_status"] == "passed"
            assert result["verification_status"] == "passed"
            assert result["tool_free"] is True
            assert result["candidate_output"].startswith("1.")
            assert [name for name, _ in llm.calls] == [
                "plan_task",
                "complete",
                "verify_task_result",
            ]
            assert llm.calls[1][1]["context"]
            assert llm.calls[0][1]["agent"].common_agent_configuration == (
                "Shared workspace quality and safety context."
            )
            assert llm.calls[2][1]["tool_history"] == []
            assert llm.calls[2][1]["web_evidence"] is None
            assert before_agents == after_agents == 1
            assert before_providers == after_providers == 1
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_task_preflight_marks_kernel_plan_fallback_as_partial():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        llm = RecordingTaskLLM(plan_mode="invalid")
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=llm,
            )
            assert result["status"] == "partial"
            assert result["planning_status"] == "fallback"
            assert result["plan_source"] == "kernel_fallback"
            assert result["execution_status"] == "passed"
            assert result["verification_status"] == "passed"
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_task_preflight_does_not_accept_missing_verification_coverage():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        llm = RecordingTaskLLM(verification_mode="omit")
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=llm,
            )
            assert result["status"] == "partial"
            assert result["verification_status"] == "incomplete"
            assert result["verification"]["verified"] is False
            assert any(
                "omitted required acceptance criterion" in blocker
                for blocker in result["verification"]["blockers"]
            )
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_task_preflight_fails_without_matching_provider():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(_agent())
            await session.commit()
            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=RecordingTaskLLM(),
            )
            assert result["status"] == "failed"
            assert result["code"] == "no_enabled_matching_provider"
        await engine.dispose()

    asyncio.run(scenario())



def test_agent_task_preflight_reports_safe_stage_errors_and_timings():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        llm = RecordingTaskLLM(plan_mode="raise", verification_mode="raise")
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=llm,
            )
            assert result["status"] == "partial"
            assert result["planning_issue"] == "provider_error"
            assert result["stage_errors"] == {
                "planning": "RuntimeError",
                "verification": "RuntimeError",
            }
            assert set(result["stage_latencies_ms"]) == {
                "planning_ms", "execution_ms", "verification_ms"
            }
            assert all(
                type(value) is int and value >= 0
                for value in result["stage_latencies_ms"].values()
            )
            assert "sensitive details" not in str(result)
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_task_preflight_reports_execution_failure_with_elapsed_time():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        llm = RecordingTaskLLM(execution_mode="raise")
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=llm,
            )
            assert result["status"] == "failed"
            assert result["execution_status"] == "failed"
            assert result["verification_status"] == "not_run"
            assert result["stage_errors"] == {"execution": "RuntimeError"}
            assert "planning_ms" in result["stage_latencies_ms"]
            assert "execution_ms" in result["stage_latencies_ms"]
            assert result["total_latency_ms"] >= result["stage_latencies_ms"]["execution_ms"]
            assert "sensitive details" not in str(result)
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_task_preflight_reports_invalid_plan_separately_from_provider_error():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        llm = RecordingTaskLLM(plan_mode="invalid")
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=llm,
            )
            assert result["planning_issue"] == "invalid_or_incomplete_plan"
            assert result["stage_errors"] == {}
        await engine.dispose()

    asyncio.run(scenario())


def test_agent_task_preflight_does_not_expose_planner_or_verifier_exception_text():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        llm = RecordingTaskLLM(plan_mode="raise", verification_mode="raise")
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()
            result = await agent_task_preflight.run_agent_task_preflight(
                session,
                agent_id="task-preflight-agent",
                llm_service=llm,
            )
            serialized = str(result)
            assert result["status"] == "partial"
            assert "sensitive details" not in serialized
            assert "verification provider error" not in serialized
            assert result["verification_status"] == "unavailable"
            assert result["verification"]["verified"] is False
        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_task_preflight_runs_enabled_agents_in_stable_order(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        called = []

        async def run_one(session, *, agent_id=None, task=None, llm_service=None):
            called.append((agent_id, task))
            return {"status": "passed", "agent_id": agent_id, "tool_free": True}

        monkeypatch.setattr(agent_task_preflight, "run_agent_task_preflight", run_one)
        async with sessions() as session:
            first = _agent()
            first.id = "agent-b"
            first.name = "Agent B"
            second = _agent()
            second.id = "agent-a"
            second.name = "Agent A"
            disabled = _agent()
            disabled.id = "agent-disabled"
            disabled.name = "Disabled Agent"
            disabled.enabled = False
            session.add_all([first, second, disabled])
            await session.commit()

            result = await agent_task_preflight.run_all_agents_task_preflight(
                session,
                task="Create a short implementation checklist.",
            )

            assert result["status"] == "passed"
            assert result["enabled_agent_count"] == 2
            assert result["selected_agent_count"] == 2
            assert result["passed_agent_count"] == 2
            assert result["partial_agent_count"] == 0
            assert result["failed_agent_count"] == 0
            assert result["agents_not_in_batch_count"] == 0
            assert called == [
                ("agent-a", "Create a short implementation checklist."),
                ("agent-b", "Create a short implementation checklist."),
            ]
        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_task_preflight_is_partial_when_agents_fail_or_are_untested(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        called = []

        async def run_one(session, *, agent_id=None, task=None, llm_service=None):
            called.append(agent_id)
            return {
                "status": "passed" if agent_id == "agent-a" else "failed",
                "agent_id": agent_id,
            }

        monkeypatch.setattr(agent_task_preflight, "run_agent_task_preflight", run_one)
        async with sessions() as session:
            for agent_id in ("agent-a", "agent-b", "agent-c"):
                agent = _agent()
                agent.id = agent_id
                agent.name = agent_id
                session.add(agent)
            await session.commit()

            result = await agent_task_preflight.run_all_agents_task_preflight(
                session,
                max_agents=2,
            )

            assert result["status"] == "partial"
            assert result["enabled_agent_count"] == 3
            assert result["selected_agent_count"] == 2
            assert result["passed_agent_count"] == 1
            assert result["failed_agent_count"] == 1
            assert result["agents_not_in_batch_count"] == 1
            assert called == ["agent-a", "agent-b"]
        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_task_preflight_reports_empty_configuration_and_bounds_batch_size():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            result = await agent_task_preflight.run_all_agents_task_preflight(session)
            assert result["status"] == "failed"
            assert result["code"] == "no_enabled_agent"
            assert result["results"] == []

            for invalid_limit in (0, 11, True, "2"):
                try:
                    await agent_task_preflight.run_all_agents_task_preflight(
                        session,
                        max_agents=invalid_limit,
                    )
                except ValueError:
                    pass
                else:
                    raise AssertionError("Invalid max_agents must be rejected")
        await engine.dispose()

    asyncio.run(scenario())



def test_all_agent_task_preflight_offset_continues_after_the_first_batch(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        called = []

        async def run_one(session, *, agent_id=None, task=None, llm_service=None):
            called.append(agent_id)
            return {
                "status": "passed",
                "agent_id": agent_id,
                "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                "total_latency_ms": 120,
            }

        monkeypatch.setattr(agent_task_preflight, "run_agent_task_preflight", run_one)
        async with sessions() as session:
            for agent_id in ("agent-a", "agent-b", "agent-c"):
                agent = _agent()
                agent.id = agent_id
                agent.name = agent_id
                session.add(agent)
            await session.commit()

            first_batch = await agent_task_preflight.run_all_agents_task_preflight(
                session,
                max_agents=2,
            )
            second_batch = await agent_task_preflight.run_all_agents_task_preflight(
                session,
                max_agents=2,
                offset=first_batch["next_offset"],
            )

            assert first_batch["status"] == "partial"
            assert first_batch["batch_status"] == "passed"
            assert first_batch["agents_remaining_after_batch"] == 1
            assert first_batch["next_offset"] == 2
            assert first_batch["agents_not_in_batch_count"] == 1

            assert second_batch["status"] == "partial"
            assert second_batch["batch_status"] == "passed"
            assert second_batch["agents_before_offset"] == 2
            assert second_batch["selected_agent_count"] == 1
            assert second_batch["agents_remaining_after_batch"] == 0
            assert second_batch["next_offset"] is None
            assert second_batch["agents_not_in_batch_count"] == 2
            assert second_batch["usage"] == {
                "input_tokens": 10,
                "output_tokens": 5,
                "total_tokens": 15,
            }
            assert second_batch["total_latency_ms"] == 120
            assert called == ["agent-a", "agent-b", "agent-c"]
        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_task_preflight_rejects_negative_or_out_of_range_offsets():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            for invalid_offset in (-1, True, "1"):
                try:
                    await agent_task_preflight.run_all_agents_task_preflight(
                        session,
                        offset=invalid_offset,
                    )
                except ValueError:
                    pass
                else:
                    raise AssertionError("Invalid offset must be rejected")

            agent = _agent()
            session.add(agent)
            await session.commit()
            result = await agent_task_preflight.run_all_agents_task_preflight(
                session,
                offset=1,
            )
            assert result["status"] == "failed"
            assert result["code"] == "agent_batch_offset_out_of_range"
            assert result["selected_agent_count"] == 0
        await engine.dispose()

    asyncio.run(scenario())



def test_all_agent_task_preflight_isolates_unexpected_agent_errors(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        called = []

        async def run_one(session, *, agent_id=None, task=None, llm_service=None):
            called.append(agent_id)
            if agent_id == "agent-b":
                raise RuntimeError("private provider diagnostic detail")
            return {"status": "passed", "agent_id": agent_id}

        monkeypatch.setattr(agent_task_preflight, "run_agent_task_preflight", run_one)
        async with sessions() as session:
            for agent_id in ("agent-c", "agent-a", "agent-b"):
                agent = _agent()
                agent.id = agent_id
                agent.name = agent_id
                session.add(agent)
            await session.commit()

            result = await agent_task_preflight.run_all_agents_task_preflight(session)

            assert result["status"] == "partial"
            assert result["selected_agent_count"] == 3
            assert result["passed_agent_count"] == 2
            assert result["failed_agent_count"] == 1
            assert called == ["agent-a", "agent-b", "agent-c"]
            failed = next(item for item in result["results"] if item["agent_id"] == "agent-b")
            assert failed["code"] == "agent_task_preflight_internal_error"
            assert failed["error_type"] == "RuntimeError"
            assert "private provider diagnostic detail" not in str(result)
        await engine.dispose()

    asyncio.run(scenario())

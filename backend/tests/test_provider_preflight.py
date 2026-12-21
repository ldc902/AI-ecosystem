import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import provider_preflight
from app.models import Agent, Base, Provider


class RecordingLLM:
    def __init__(self, response="ECOSYSTEM_PROVIDER_OK"):
        self.response = response
        self.calls = []

    async def complete(self, **kwargs):
        self.calls.append(kwargs)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _agent(agent_id="preflight-agent", model="openai/gpt-test", name="Preflight Agent"):
    return Agent(
        id=agent_id,
        name=name,
        role="",
        description="Provider preflight test agent",
        query="",
        model=model,
        system_prompt="You are a general-purpose test agent.",
        max_tokens=128,
        enabled=True,
    )


def _provider(provider_type="openai", **overrides):
    values = {
        "provider_type": provider_type,
        "name": f"{provider_type.title()} test provider",
        "api_base": "https://provider.example/v1",
        "api_key_encrypted": "test-ciphertext",
        "enabled": True,
    }
    values.update(overrides)
    return Provider(**values)


def _database():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    return engine, sessions


def test_provider_preflight_runs_one_low_token_tool_free_inference_without_writing_data(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(provider_preflight, "decrypt_secret", lambda value: "decrypted-test-key")
        llm = RecordingLLM()
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()

            before = await session.scalar(
                select(func.count(Agent.id))
            )
            result = await provider_preflight.run_provider_preflight(
                session,
                llm_service=llm,
            )
            after = await session.scalar(
                __import__("sqlalchemy").select(__import__("sqlalchemy").func.count(Agent.id))
            )

            assert result["status"] == "passed"
            assert result["code"] == "provider_inference_succeeded"
            assert result["marker_confirmed"] is True
            assert result["model"] == "openai/gpt-test"
            assert result["provider_type"] == "openai"
            assert result["latency_ms"] >= 0
            assert len(llm.calls) == 1
            call = llm.calls[0]
            assert call["prompt"] == provider_preflight.PROBE_PROMPT
            assert call["context"] == []
            assert call["max_tokens"] == 32
            assert call["provider"].api_key == "decrypted-test-key"
            assert "tool" not in call
            assert before == after == 1
            assert "decrypted-test-key" not in str(result)

        await engine.dispose()

    asyncio.run(scenario())


def test_provider_preflight_can_test_local_ollama_without_an_api_key(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(
            provider_preflight,
            "decrypt_secret",
            lambda value: pytest.fail("Ollama without an encrypted key should not decrypt a key"),
        )
        llm = RecordingLLM()
        async with sessions() as session:
            session.add_all([
                _agent(model="ollama/qwen3:1.7b"),
                _provider(
                    "ollama",
                    api_base="http://ollama:11434",
                    api_key_encrypted=None,
                ),
            ])
            await session.commit()

            result = await provider_preflight.run_provider_preflight(
                session,
                agent_id="preflight-agent",
                llm_service=llm,
            )

            assert result["status"] == "passed"
            assert result["provider_type"] == "ollama"
            assert len(llm.calls) == 1
            assert llm.calls[0]["provider"].api_key is None
            assert llm.calls[0]["provider"].api_base == "http://ollama:11434"

        await engine.dispose()

    asyncio.run(scenario())


def test_provider_preflight_fails_closed_for_unreadable_credentials(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        def fail_decrypt(_value):
            raise ValueError("sensitive ciphertext detail")

        monkeypatch.setattr(provider_preflight, "decrypt_secret", fail_decrypt)
        llm = RecordingLLM()
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()

            result = await provider_preflight.run_provider_preflight(
                session,
                llm_service=llm,
            )

            assert result["status"] == "failed"
            assert result["code"] == "provider_credential_unreadable"
            assert "sensitive ciphertext detail" not in str(result)
            assert llm.calls == []

        await engine.dispose()

    asyncio.run(scenario())


def test_provider_preflight_reports_unavailable_provider_without_exposing_exception(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(provider_preflight, "decrypt_secret", lambda value: "decrypted-test-key")
        llm = RecordingLLM(RuntimeError("provider failure with sensitive-key-material"))
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()

            result = await provider_preflight.run_provider_preflight(
                session,
                llm_service=llm,
            )

            assert result["status"] == "failed"
            assert result["code"] == "provider_inference_failed"
            assert "sensitive-key-material" not in str(result)
            assert len(llm.calls) == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_provider_preflight_reports_missing_or_disabled_agent_and_provider():
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            result = await provider_preflight.run_provider_preflight(session)
            assert result["code"] == "no_enabled_agent"

            disabled = _agent()
            disabled.enabled = False
            session.add(disabled)
            await session.commit()
            result = await provider_preflight.run_provider_preflight(
                session,
                agent_id=disabled.id,
            )
            assert result["code"] == "agent_not_found_or_disabled"

            enabled = _agent(agent_id="enabled-agent")
            enabled.name = "Enabled Preflight Agent"
            session.add(enabled)
            await session.commit()
            result = await provider_preflight.run_provider_preflight(
                session,
                agent_id=enabled.id,
            )
            assert result["code"] == "no_enabled_matching_provider"
            assert result["model"] == enabled.model

        await engine.dispose()

    asyncio.run(scenario())




def test_all_agent_provider_preflight_checks_each_enabled_model_sequentially(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(provider_preflight, "decrypt_secret", lambda value: "decrypted-test-key")
        agents = [
            _agent(agent_id="agent-a", model="openai/gpt-a", name="Provider Agent A"),
            _agent(agent_id="agent-b", model="ollama/qwen3:1.7b", name="Provider Agent B"),
            _agent(agent_id="agent-c", model="openai/gpt-c", name="Provider Agent C"),
        ]
        providers = [
            _provider("openai"),
            _provider("ollama", api_base="http://ollama:11434", api_key_encrypted=None),
        ]

        class PerAgentLLM:
            def __init__(self):
                self.calls = []
                self.active = 0
                self.max_active = 0

            async def complete(self, **kwargs):
                self.active += 1
                self.max_active = max(self.max_active, self.active)
                self.calls.append({
                    "agent_id": kwargs["agent"].id,
                    "provider_type": kwargs["provider"].provider_type,
                    "max_tokens": kwargs["max_tokens"],
                })
                self.active -= 1
                return "ECOSYSTEM_PROVIDER_OK"

        llm = PerAgentLLM()
        async with sessions() as session:
            session.add_all([*agents, *providers])
            await session.commit()
            before = await session.scalar(select(func.count(Agent.id)))

            result = await provider_preflight.run_all_agents_provider_preflight(
                session,
                max_agents=10,
                llm_service=llm,
            )

            after = await session.scalar(select(func.count(Agent.id)))
            assert result["status"] == "passed"
            assert result["batch_status"] == "passed"
            assert result["enabled_agent_count"] == 3
            assert result["selected_agent_count"] == 3
            assert result["passed_agent_count"] == 3
            assert result["failed_agent_count"] == 0
            assert result["next_offset"] is None
            assert result["sequential_execution"] is True
            assert [call["agent_id"] for call in llm.calls] == ["agent-a", "agent-b", "agent-c"]
            assert [call["provider_type"] for call in llm.calls] == ["openai", "ollama", "openai"]
            assert all(call["max_tokens"] == 32 for call in llm.calls)
            assert llm.max_active == 1
            assert before == after == 3
            assert "decrypted-test-key" not in str(result)

        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_provider_preflight_supports_bounded_offsets(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(provider_preflight, "decrypt_secret", lambda value: "decrypted-test-key")
        agents = [
            _agent(agent_id=f"agent-{letter}", model="openai/gpt-test", name=f"Provider Agent {letter.upper()}")
            for letter in "abcd"
        ]
        llm = RecordingLLM()
        async with sessions() as session:
            session.add_all([*agents, _provider()])
            await session.commit()

            first = await provider_preflight.run_all_agents_provider_preflight(
                session, max_agents=2, offset=0, llm_service=llm,
            )
            assert first["status"] == "partial"
            assert first["batch_status"] == "passed"
            assert first["enabled_agent_count"] == 4
            assert first["selected_agent_count"] == 2
            assert first["agents_not_in_batch_count"] == 2
            assert first["agents_remaining_after_batch"] == 2
            assert first["next_offset"] == 2
            assert [call["agent"].id for call in llm.calls] == ["agent-a", "agent-b"]

            llm.calls.clear()
            second = await provider_preflight.run_all_agents_provider_preflight(
                session, max_agents=2, offset=2, llm_service=llm,
            )
            assert second["status"] == "partial"
            assert second["batch_status"] == "passed"
            assert second["selected_agent_count"] == 2
            assert second["agents_remaining_after_batch"] == 0
            assert second["next_offset"] is None
            assert [call["agent"].id for call in llm.calls] == ["agent-c", "agent-d"]

        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_provider_preflight_continues_after_one_agent_fails(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(provider_preflight, "decrypt_secret", lambda value: "decrypted-test-key")
        agents = [
            _agent(agent_id="agent-a", model="openai/gpt-test", name="Mixed Provider Agent A"),
            _agent(agent_id="agent-b", model="missing/gpt-test", name="Mixed Provider Agent B"),
            _agent(agent_id="agent-c", model="openai/gpt-test", name="Mixed Provider Agent C"),
        ]

        class MixedResultLLM:
            def __init__(self):
                self.calls = []

            async def complete(self, **kwargs):
                self.calls.append(kwargs["agent"].id)
                if kwargs["agent"].id == "agent-c":
                    raise RuntimeError("private provider detail")
                return "ECOSYSTEM_PROVIDER_OK"

        llm = MixedResultLLM()
        async with sessions() as session:
            session.add_all([*agents, _provider()])
            await session.commit()
            result = await provider_preflight.run_all_agents_provider_preflight(
                session, llm_service=llm,
            )

            assert result["status"] == "partial"
            assert result["batch_status"] == "partial"
            assert result["passed_agent_count"] == 1
            assert result["failed_agent_count"] == 2
            assert [item["agent_id"] for item in result["results"]] == [
                "agent-a", "agent-b", "agent-c",
            ]
            assert result["results"][1]["code"] == "no_enabled_matching_provider"
            assert result["results"][2]["code"] == "provider_inference_failed"
            assert "private provider detail" not in str(result)
            assert llm.calls == ["agent-a", "agent-c"]

        await engine.dispose()

    asyncio.run(scenario())


def test_all_agent_provider_preflight_rejects_invalid_batch_bounds():
    async def scenario():
        with pytest.raises(ValueError, match="max_agents must be an integer"):
            await provider_preflight.run_all_agents_provider_preflight(
                None, max_agents=11,
            )
        with pytest.raises(ValueError, match="offset must be a non-negative integer"):
            await provider_preflight.run_all_agents_provider_preflight(
                None, offset=-1,
            )

    asyncio.run(scenario())


def test_provider_preflight_benchmark_reports_warmup_and_measured_latency_without_writes(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(provider_preflight, "decrypt_secret", lambda value: "decrypted-test-key")
        llm = RecordingLLM()
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()

            before = await session.scalar(select(func.count(Agent.id)))
            result = await provider_preflight.run_provider_preflight_benchmark(
                session,
                agent_id="preflight-agent",
                runs=4,
                warmup_runs=1,
                llm_service=llm,
            )
            after = await session.scalar(select(func.count(Agent.id)))

            assert result["status"] == "passed"
            assert result["code"] == "provider_benchmark_succeeded"
            assert result["marker_confirmed"] is True
            assert result["warmup_runs_completed"] == 1
            assert len(result["warmup_latencies_ms"]) == 1
            assert result["measured_runs_completed"] == 4
            assert len(result["measured_latencies_ms"]) == 4
            assert result["min_latency_ms"] <= result["median_latency_ms"]
            assert result["median_latency_ms"] <= result["p95_latency_ms"]
            assert result["p95_latency_ms"] <= result["max_latency_ms"]
            assert len(llm.calls) == 5
            assert before == after == 1
            assert "decrypted-test-key" not in str(result)

        await engine.dispose()

    asyncio.run(scenario())


def test_provider_preflight_benchmark_stops_when_a_warmup_request_fails(monkeypatch):
    async def scenario():
        engine, sessions = _database()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        monkeypatch.setattr(provider_preflight, "decrypt_secret", lambda value: "decrypted-test-key")
        llm = RecordingLLM(response=" ")
        async with sessions() as session:
            session.add_all([_agent(), _provider()])
            await session.commit()

            result = await provider_preflight.run_provider_preflight_benchmark(
                session,
                agent_id="preflight-agent",
                runs=3,
                warmup_runs=1,
                llm_service=llm,
            )

            assert result["status"] == "failed"
            assert result["phase"] == "warmup"
            assert result["code"] == "empty_provider_response"
            assert result["warmup_runs_completed"] == 0
            assert result["measured_runs_completed"] == 0
            assert len(llm.calls) == 1

        await engine.dispose()

    asyncio.run(scenario())


def test_provider_preflight_benchmark_rejects_unbounded_sample_counts():
    async def scenario():
        with pytest.raises(ValueError, match="runs must be an integer"):
            await provider_preflight.run_provider_preflight_benchmark(None, runs=21)
        with pytest.raises(ValueError, match="warmup_runs must be an integer"):
            await provider_preflight.run_provider_preflight_benchmark(None, warmup_runs=6)

    asyncio.run(scenario())

import asyncio
import json

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent_core import (
    _shareable_product_verification_context,
    remember_agent_turn,
    search_workflow_memory,
)
from app.models import Agent, Base, RunRecord


def _agent(agent_id: str, name: str) -> Agent:
    return Agent(
        id=agent_id,
        name=name,
        model="openai/gpt-4o-mini",
        system_prompt="You are a reliable autonomous specialist.",
        query="Handle the supplied task.",
    )


def _run(run_id: str) -> RunRecord:
    return RunRecord(
        id=run_id,
        prompt="Build and verify a digital product.",
        strategy="workflow",
        status="completed",
    )


def _product_check_history(
    *,
    digest: str = "a" * 64,
    action: str = "node_check",
    status: str = "passed",
    call_id: str = "private-check-call",
    product_id: str = "private-product-id-999",
    product_name: str = "Confidential Prototype",
    path: str = "src/internal/secret.js",
    stdout: str = "RAW_PRIVATE_STDOUT",
    stderr: str = "RAW_PRIVATE_STDERR",
) -> list[dict]:
    result = {
        "product_id": product_id,
        "product_name": product_name,
        "path": path,
        "action": action,
        "status": status,
        "artifact_revision_sha256": digest,
        "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
        "artifact_file_count": 2,
        "exit_code": 0 if status == "passed" else 1,
        "duration_ms": 123,
        "stdout": stdout,
        "stderr": stderr,
    }
    return [
        {
            "role": "assistant",
            "tool_calls": [
                {
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": "run_workspace_product_check",
                        "arguments": json.dumps({
                            "product_id": product_id,
                            "action": action,
                            "path": path,
                        }),
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": call_id,
            "content": json.dumps(result),
        },
    ]


def test_shareable_product_verification_receipt_exposes_only_validated_metadata():
    digest = "b" * 64
    history = _product_check_history(digest=digest)
    shared = _shareable_product_verification_context(history)

    assert "action=node_check" in shared
    assert "status=passed" in shared
    assert f"revision_sha256={digest}" in shared
    assert "fingerprint=sha256-canonical-json-v1" in shared
    assert "file_count=2" in shared
    assert "exit_code=0" in shared

    for private_value in (
        "private-product-id-999",
        "Confidential Prototype",
        "src/internal/secret.js",
        "RAW_PRIVATE_STDOUT",
        "RAW_PRIVATE_STDERR",
        "private-check-call",
    ):
        assert private_value not in shared


def test_shareable_product_verification_receipts_reject_untrusted_or_incomplete_results():
    invalid_history = _product_check_history(
        digest="not-a-sha256-digest",
        call_id="invalid-digest",
    )
    wrong_algorithm = _product_check_history(
        digest="c" * 64,
        call_id="wrong-algorithm",
    )
    wrong_algorithm[1]["content"] = json.dumps({
        **json.loads(wrong_algorithm[1]["content"]),
        "artifact_fingerprint_algorithm": "untrusted-v2",
    })
    unrelated_tool = [
        {
            "role": "assistant",
            "tool_calls": [{
                "id": "other-tool",
                "type": "function",
                "function": {
                    "name": "read_workspace_product_file",
                    "arguments": "{}",
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "other-tool",
            "content": json.dumps({
                "action": "node_check",
                "status": "passed",
                "artifact_revision_sha256": "d" * 64,
                "artifact_fingerprint_algorithm": "sha256-canonical-json-v1",
                "artifact_file_count": 1,
                "exit_code": 0,
            }),
        },
    ]

    assert _shareable_product_verification_context(
        invalid_history + wrong_algorithm + unrelated_tool
    ) == ""


def test_product_verification_receipts_are_searchable_across_sessions_for_participants_only():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add_all([
                _agent("agent-a", "Agent A"),
                _agent("agent-b", "Agent B"),
                _agent("agent-c", "Agent C"),
                _run("run-a"),
                _run("run-c"),
            ])
            await session.flush()

            await remember_agent_turn(
                session,
                agent_id="agent-a",
                run_id="run-a",
                session_id="previous-session",
                task="Build a digital product and verify its saved revision.",
                context=[("Plan", "Create the product and run a local validation.")],
                response="The current saved revision passed the Node check.",
                status="completed",
                tool_history=_product_check_history(digest="e" * 64),
            )
            await remember_agent_turn(
                session,
                agent_id="agent-c",
                run_id="run-c",
                session_id="previous-session",
                task="Build and verify a different private product.",
                context=[("Plan", "This contribution belongs to a non-participant.")],
                response="OTHER_AGENT_PRIVATE_CHECK",
                status="completed",
                tool_history=_product_check_history(
                    digest="f" * 64,
                    call_id="other-agent-check",
                    product_id="other-private-product-id",
                    product_name="Other Agent Private Product",
                    stdout="OTHER_AGENT_PRIVATE_STDOUT",
                ),
            )
            await session.commit()

            # Omitting session_id is the cross-session search mode. Results
            # remain restricted to the agent IDs participating in the new run.
            found = await search_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-a", "agent-b"],
                query="product verification revision sha256",
                limit=10,
                session_id=None,
            )
            assert found["match_count"] == 1
            match = found["matches"][0]
            assert match["agent_name"] == "Agent A"
            assert f"revision_sha256={'e' * 64}" in match["shared_context"]
            assert "OTHER_AGENT_PRIVATE_CHECK" not in json.dumps(found)
            assert "OTHER_AGENT_PRIVATE_STDOUT" not in json.dumps(found)
            assert "other-private-product-id" not in json.dumps(found)

            same_session_only = await search_workflow_memory(
                session,
                workflow_id="workspace",
                agent_ids=["agent-a", "agent-b"],
                query="product verification revision sha256",
                limit=10,
                session_id="new-session",
            )
            assert same_session_only["match_count"] == 0

        await engine.dispose()

    asyncio.run(scenario())

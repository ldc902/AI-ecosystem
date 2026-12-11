import asyncio
import json
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
import pytest

from app.action_journal import (
    external_action_fingerprints,
    reserve_external_action,
)
from app.models import AgentToolAction, Base, RunRecord


def _sessions():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def _run():
    return RunRecord(
        id="journal-run",
        prompt="Send the approved report.",
        strategy="workflow",
        status="running",
        execution_state={"request": {"agent_ids": ["agent-1"], "connections": []}},
    )


async def _reserve(session, *, arguments=None, integration_id="calendar-service"):
    return await reserve_external_action(
        session,
        run_id="journal-run",
        agent_id="agent-1",
        agent_name="Assistant",
        integration_id=integration_id,
        integration_name="Calendar",
        tool_name="send_report",
        operation_id="send_report",
        http_method="POST",
        path="/reports/send",
        arguments=arguments if arguments is not None else {"report_id": "r-1"},
    )


def test_action_journal_reuses_a_completed_result_without_dispatching_again():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run())
            await session.commit()
            first = await _reserve(session)
            assert first.should_dispatch is True
            assert first.disposition == "new"
            assert first.action.status == "reserved"
            assert first.action.dispatch_attempts == 0
            first.action.dispatch_attempts = 1
            first.action.status = "executed"
            first.action.result = json.dumps({"status_code": 200, "message": "sent"})
            first.action.completed_at = datetime.now(timezone.utc)
            await session.commit()

        async with sessions() as session:
            second = await _reserve(session)
            assert second.should_dispatch is False
            assert second.disposition == "completed"
            assert second.action.id == first.action.id
            assert second.action.dispatch_attempts == 1
            assert second.tool_result() == {
                "status_code": 200,
                "message": "sent",
                "reused_from_journal": True,
            }

        await engine.dispose()

    asyncio.run(scenario())


def test_started_action_without_terminal_result_becomes_outcome_unknown():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run())
            await session.commit()
            first = await _reserve(session)
            first.action.status = "started"
            first.action.dispatch_attempts = 1
            await session.commit()

        async with sessions() as session:
            recovered = await _reserve(session)
            assert recovered.should_dispatch is False
            assert recovered.disposition == "outcome_unknown"
            assert recovered.action.status == "outcome_unknown"
            result = recovered.tool_result()
            assert result["outcome_unknown"] is True
            assert result["executed"] is False
            await session.commit()

        async with sessions() as session:
            repeated = await _reserve(session)
            assert repeated.should_dispatch is False
            assert repeated.disposition == "outcome_unknown"

        await engine.dispose()

    asyncio.run(scenario())


def test_authentication_rejection_can_be_retried_after_credentials_are_refreshed():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run())
            await session.commit()
            first = await _reserve(session)
            first.action.dispatch_attempts = 1
            first.action.status = "waiting_for_auth"
            first.action.error = "The service rejected its old credential."
            first.action.completed_at = None
            await session.commit()

        async with sessions() as session:
            retry = await _reserve(session)
            assert retry.should_dispatch is True
            assert retry.disposition == "reauthenticated_retry"
            assert retry.action.id == first.action.id
            assert retry.action.status == "reserved"
            assert retry.action.error is None
            assert retry.action.dispatch_attempts == 1
            await session.commit()

        await engine.dispose()

    asyncio.run(scenario())


def test_blocked_and_pending_approval_actions_are_never_redispatched():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run())
            await session.commit()
            blocked = await _reserve(session)
            blocked.action.status = "blocked"
            blocked.action.error = "No write grant."
            blocked.action.result = json.dumps({"blocked": True})
            await session.commit()

        async with sessions() as session:
            replay = await _reserve(session)
            assert replay.should_dispatch is False
            assert replay.disposition == "blocked"
            assert replay.tool_result()["blocked"] is True
            replay.action.status = "pending_approval"
            replay.action.result = "Waiting for workspace administrator approval."
            await session.commit()

        async with sessions() as session:
            pending = await _reserve(session)
            assert pending.should_dispatch is False
            assert pending.disposition == "pending_approval"
            assert pending.tool_result()["status"] == "pending_approval"
            assert pending.tool_result()["action_id"] == blocked.action.id

        await engine.dispose()

    asyncio.run(scenario())


def test_action_fingerprints_are_stable_and_bind_run_agent_integration_and_arguments():
    common = {
        "run_id": "run-1",
        "agent_id": "agent-1",
        "integration_id": "service-1",
        "tool_name": "update_record",
        "operation_id": "update_record",
        "http_method": "patch",
        "path": "/records/{id}",
    }
    key_one, args_one = external_action_fingerprints(
        **common, arguments={"record_id": "r-1", "body": {"b": 2, "a": 1}}
    )
    key_two, args_two = external_action_fingerprints(
        **common, arguments={"body": {"a": 1, "b": 2}, "record_id": "r-1"}
    )
    changed_key, changed_args = external_action_fingerprints(
        **common, arguments={"record_id": "r-2", "body": {"b": 2, "a": 1}}
    )
    other_service_key, _ = external_action_fingerprints(
        **{**common, "integration_id": "service-2"},
        arguments={"record_id": "r-1", "body": {"b": 2, "a": 1}},
    )

    assert key_one == key_two
    assert args_one == args_two
    assert key_one != changed_key
    assert args_one != changed_args
    assert key_one != other_service_key


def test_reserved_action_can_be_dispatched_after_worker_stops_before_dispatch_boundary():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run())
            await session.commit()
            first = await _reserve(session)
            assert first.action.status == "reserved"
            assert first.action.dispatch_attempts == 0
            await session.commit()

        async with sessions() as session:
            recovered = await _reserve(session)
            assert recovered.should_dispatch is True
            assert recovered.disposition == "reserved"
            assert recovered.action.id == first.action.id
            recovered.action.status = "not_dispatched"
            recovered.action.completed_at = datetime.now(timezone.utc)
            await session.commit()

        async with sessions() as session:
            action = await _reserve(session)
            assert action.should_dispatch is False
            assert action.disposition == "not_dispatched"
            assert action.tool_result()["executed"] is False

        await engine.dispose()

    asyncio.run(scenario())


def test_database_unique_constraint_prevents_duplicate_run_action_reservations():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        async with sessions() as session:
            session.add(_run())
            await session.commit()
            first = await _reserve(session)
            await session.commit()
            duplicate = AgentToolAction(
                id="duplicate-action",
                run_id="journal-run",
                agent_id="agent-1",
                agent_name="Assistant",
                integration_id="calendar-service",
                integration_name="Calendar",
                tool_name="send_report",
                operation_id="send_report",
                http_method="POST",
                path="/reports/send",
                arguments={"report_id": "r-1"},
                idempotency_key=first.action.idempotency_key,
                arguments_sha256=first.action.arguments_sha256,
                dispatch_attempts=0,
                status="reserved",
            )
            session.add(duplicate)
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()

        await engine.dispose()

    asyncio.run(scenario())


def test_action_journal_hashes_full_request_but_stores_only_redacted_audit_arguments():
    async def scenario():
        engine, sessions = _sessions()
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        request_arguments = {
            "to": ["recipient@example.net"],
            "subject": "Project handoff",
            "text_body": "Private message contents must not be persisted.",
        }
        audit_arguments = {
            "to": ["recipient@example.net"],
            "subject": "Project handoff",
            "recipient_count": 1,
        }
        async with sessions() as session:
            session.add(_run())
            await session.commit()
            action = await reserve_external_action(
                session,
                run_id="journal-run",
                agent_id="agent-1",
                agent_name="Assistant",
                integration_id="resend-email-sender",
                integration_name="Resend email",
                tool_name="send_workspace_email",
                operation_id="send_workspace_email",
                http_method="HTTPS",
                path="/emails",
                arguments=request_arguments,
                stored_arguments=audit_arguments,
            )
            expected_key, expected_digest = external_action_fingerprints(
                run_id="journal-run",
                agent_id="agent-1",
                integration_id="resend-email-sender",
                tool_name="send_workspace_email",
                operation_id="send_workspace_email",
                http_method="HTTPS",
                path="/emails",
                arguments=request_arguments,
            )
            assert action.action.idempotency_key == expected_key
            assert action.action.arguments_sha256 == expected_digest
            assert action.action.arguments == audit_arguments
            assert "text_body" not in action.action.arguments
            await session.commit()

        await engine.dispose()

    asyncio.run(scenario())


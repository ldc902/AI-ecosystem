import asyncio
import json

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import Agent, AgentExecution, AgentToolAction, Base, Provider
from app.orchestrator import AgentOrchestrator, _github_pull_request_merge_block_reason
from app.schemas import RunCreate


def _pull_request(**changes):
    value = {
        "state": "open",
        "merged": False,
        "draft": False,
        "mergeable": True,
        "mergeable_state": "clean",
        "head": {"sha": "a" * 40},
    }
    value.update(changes)
    return value


def _checks(**changes):
    value = {
        "combined_status": "success",
        "statuses": [],
        "check_runs": [],
    }
    value.update(changes)
    return value


def test_merge_preflight_allows_open_mergeable_pr_with_successful_checks():
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(
            statuses=[{"context": "unit tests", "state": "success"}],
            check_runs=[{"name": "CI", "status": "completed", "conclusion": "success"}],
        ),
    )
    assert reason is None


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"state": "closed"}, "not open"),
        ({"merged": True}, "not open"),
        ({"draft": True}, "Draft"),
        ({"mergeable": False}, "not confirmed"),
        ({"mergeable": None}, "not confirmed"),
        ({"mergeable_state": "dirty"}, "dirty"),
        ({"mergeable_state": "blocked"}, "blocked"),
        ({"mergeable_state": "behind"}, "behind"),
        ({"mergeable_state": "diverged"}, "diverged"),
        ({"mergeable_state": "unstable"}, "unstable"),
    ],
)
def test_merge_preflight_rejects_unsafe_pull_request_state(changes, message):
    reason = _github_pull_request_merge_block_reason(_pull_request(**changes), _checks())
    assert reason is not None
    assert message.lower() in reason.lower()


def test_merge_preflight_rejects_failed_combined_status():
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(combined_status="failure"),
    )
    assert reason is not None
    assert "combined commit status" in reason


@pytest.mark.parametrize(
    ("state", "message"),
    [("failure", "is failure"), ("error", "is error"), ("pending", "still pending")],
)
def test_merge_preflight_rejects_failed_or_pending_status_contexts(state, message):
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(statuses=[{"context": "required-check", "state": state}]),
    )
    assert reason is not None
    assert message in reason


@pytest.mark.parametrize(
    ("status", "conclusion", "message"),
    [
        ("completed", "failure", "concluded with failure"),
        ("completed", "timed_out", "concluded with timed_out"),
        ("in_progress", None, "not complete"),
        ("queued", None, "not complete"),
    ],
)
def test_merge_preflight_rejects_failed_or_incomplete_check_runs(status, conclusion, message):
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(check_runs=[{
            "name": "integration tests",
            "status": status,
            "conclusion": conclusion,
        }]),
    )
    assert reason is not None
    assert message in reason


def test_merge_preflight_allows_pull_request_when_repository_has_no_configured_checks():
    # GitHub may return a pending aggregate status when no status contexts exist.
    # An empty status/check-run collection is treated as no CI configured.
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(combined_status="pending"),
    )
    assert reason is None


def test_merge_preflight_rejects_unknown_combined_ci_state():
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(combined_status="maintenance"),
    )
    assert reason is not None
    assert "unknown combined commit status" in reason


def test_merge_preflight_rejects_unknown_status_context_state():
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(statuses=[{"context": "future-check", "state": "skipped"}]),
    )
    assert reason is not None
    assert "unsafe or unknown state" in reason


def test_merge_preflight_rejects_unknown_check_run_conclusion():
    reason = _github_pull_request_merge_block_reason(
        _pull_request(),
        _checks(check_runs=[{
            "name": "future-check",
            "status": "completed",
            "conclusion": "superseded",
        }]),
    )
    assert reason is not None
    assert "unsafe or unknown conclusion" in reason


def test_orchestrator_does_not_call_github_merge_when_latest_ci_fails(monkeypatch):
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

        agent = Agent(
            id="pr-merge-agent",
            name="PR maintainer",
            query="Please merge PR #17 in acme/widget.",
            model="openai/gpt-4o-mini",
            system_prompt="Review repository state carefully and follow explicit authorizations.",
            web_research_enabled=False,
            max_research_searches=1,
            research_instructions="",
        )
        openai = Provider(
            id="openai-pr-merge-provider",
            provider_type="openai",
            name="OpenAI",
            api_base="https://api.openai.com/v1",
            api_key_encrypted="encrypted-openai-key",
            enabled=True,
        )
        github = Provider(
            id="github-pr-merge-provider",
            provider_type="github",
            name="GitHub",
            api_base="https://api.github.com",
            api_key_encrypted="encrypted-github-key",
            enabled=True,
        )

        class MergeRequestLLM:
            def __init__(self):
                self.turns = 0

            async def complete_with_tools(self, **kwargs):
                self.turns += 1
                if self.turns == 1:
                    call = {
                        "id": "merge-pr-17",
                        "name": "github_repository_operation",
                        "arguments": json.dumps({
                            "operation": "merge_pull_request",
                            "repository": "acme/widget",
                            "pull_request_number": 17,
                            "merge_method": "squash",
                        }),
                    }
                    return {
                        "tool_calls": [call],
                        "assistant_message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [{
                                "id": call["id"],
                                "type": "function",
                                "function": {
                                    "name": call["name"],
                                    "arguments": call["arguments"],
                                },
                            }],
                        },
                    }
                answer = "The pull request was not merged because CI is failing."
                return {
                    "tool_calls": [],
                    "content": answer,
                    "assistant_message": {"role": "assistant", "content": answer},
                }

            async def verify_task_result(self, **kwargs):
                from app.agent_planning import extract_acceptance_criteria

                criteria = extract_acceptance_criteria(kwargs.get("task_plan"))
                candidate = str(kwargs.get("candidate_output") or "").strip()
                if not criteria or not candidate:
                    return {
                        "verified": False,
                        "decision": "INCOMPLETE",
                        "summary": "The test adapter did not receive a verifiable candidate or acceptance criteria.",
                        "checks": [],
                        "blockers": ["The test verification fixture lacks required candidate evidence."],
                    }
                evidence = "Test verifier inspected the candidate output and recorded execution trace."
                return {
                    "verified": True,
                    "decision": "VERIFIED",
                    "summary": "The test verifier checked every extracted acceptance criterion.",
                    "checks": [
                        {"criterion": criterion, "status": "VERIFIED", "evidence": evidence}
                        for criterion in criteria
                    ],
                    "blockers": [],
                }

        monkeypatch.setattr("app.orchestrator.decrypt_secret", lambda _: "test-token")
        inspections = []
        check_requests = []
        merge_requests = []

        async def fake_inspect(token, repository, number):
            inspections.append((token, repository, number))
            return {
                "repository": repository,
                "number": number,
                "state": "open",
                "merged": False,
                "draft": False,
                "mergeable": True,
                "mergeable_state": "clean",
                "head": {"sha": "a" * 40},
            }

        async def fake_checks(token, repository, sha):
            check_requests.append((token, repository, sha))
            return {
                "combined_status": "failure",
                "statuses": [{"context": "required-ci", "state": "failure"}],
                "check_runs": [],
            }

        async def fake_merge(token, *, repository, number, merge_method, commit_title=None):
            merge_requests.append((repository, number, merge_method))
            return {"status": "merged", "merged": True}

        monkeypatch.setattr("app.orchestrator.inspect_github_pull_request", fake_inspect)
        monkeypatch.setattr("app.orchestrator.get_github_commit_checks", fake_checks)
        monkeypatch.setattr("app.orchestrator.merge_github_pull_request", fake_merge)

        async with sessions() as session:
            session.add_all([agent, openai, github])
            await session.commit()
            run = await AgentOrchestrator(MergeRequestLLM()).execute(
                session,
                RunCreate(agent_ids=[agent.id]),
            )
            # The safety gate correctly prevented the merge, but the user's
            # requested merge remains unfinished. Keep the run partial rather
            # than reporting a blocked side effect as completed work.
            assert run.status == "partial"
            assert "not merged" in run.result.lower()
            step = await session.scalar(
                select(AgentExecution).where(AgentExecution.run_id == run.id)
            )
            assert step is not None
            assert step.status == "partial"
            assert inspections == [("test-token", "acme/widget", 17)]
            assert check_requests == [("test-token", "acme/widget", "a" * 40)]
            assert merge_requests == []
            action = await session.scalar(
                select(AgentToolAction).where(
                    AgentToolAction.run_id == run.id,
                    AgentToolAction.operation_id == "merge_pull_request",
                )
            )
            assert action is not None
            assert action.status == "blocked"
            assert "combined commit status" in (action.result or "").lower()

        await engine.dispose()

    asyncio.run(scenario())

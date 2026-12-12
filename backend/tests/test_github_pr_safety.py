import pytest

from app.orchestrator import _github_pull_request_merge_block_reason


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

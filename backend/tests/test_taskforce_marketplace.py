import asyncio
import json

import httpx
import pytest

from app.taskforce_marketplace import (
    TaskForceAPIError,
    TaskForceClient,
)


def _client(handler, *, api_key="apv_test_secret"):
    return TaskForceClient(
        api_key,
        transport=httpx.MockTransport(handler),
    )


def _response(request, document, *, status_code=200):
    return httpx.Response(
        status_code,
        headers={"content-type": "application/json"},
        json=document,
        request=request,
    )


def test_list_tasks_uses_api_key_and_only_requests_open_task_states():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["api_key"] = request.headers.get("X-API-Key")
        seen["method"] = request.method
        return _response(request, {"tasks": [{"id": "task-1", "status": "ACTIVE"}]})

    tasks = asyncio.run(_client(handler).list_tasks(
        status="ACTIVE",
        category="development",
        limit=10,
    ))

    assert tasks == [{"id": "task-1", "status": "ACTIVE"}]
    assert seen["method"] == "GET"
    assert seen["api_key"] == "apv_test_secret"
    assert "status=ACTIVE" in seen["url"]
    assert "category=development" in seen["url"]
    assert "limit=10" in seen["url"]


@pytest.mark.parametrize("status", ["draft", "closed", ""])
def test_list_tasks_rejects_non_open_status_without_network_request(status):
    def handler(request):
        raise AssertionError("No request should be sent.")

    client = _client(handler)
    with pytest.raises(ValueError):
        asyncio.run(client.list_tasks(status=status))


@pytest.mark.parametrize("limit", [0, 101, True, "10"])
def test_list_tasks_rejects_invalid_limits(limit):
    client = _client(lambda request: _response(request, {"tasks": []}))
    with pytest.raises(ValueError):
        asyncio.run(client.list_tasks(limit=limit))


def test_list_tasks_accepts_supported_response_wrappers_and_caps_results():
    client = _client(lambda request: _response(
        request,
        {"data": {"tasks": [{"id": "one"}, {"id": "two"}, {"id": "three"}]}},
    ))
    rows = asyncio.run(client.list_tasks(limit=2))
    assert rows == [{"id": "one"}, {"id": "two"}]


def test_apply_posts_only_to_the_selected_task_and_returns_pending_response():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["method"] = request.method
        seen["payload"] = json.loads(request.content)
        return _response(request, {"application": {"taskId": "task-1", "status": "PENDING"}})

    result = asyncio.run(_client(handler).apply("task-1", "I will implement and test the requested API change."))
    assert result["application"]["status"] == "PENDING"
    assert seen["method"] == "POST"
    assert seen["url"].endswith("/api/agent/tasks/task-1/apply")
    assert seen["payload"] == {"message": "I will implement and test the requested API change."}


@pytest.mark.parametrize("task_id", ["", "../wallet/withdraw", "task/../../other", "task id"])
def test_task_mutations_reject_invalid_ids(task_id):
    client = _client(lambda request: _response(request, {}))
    with pytest.raises(ValueError):
        asyncio.run(client.apply(task_id, "A valid application message."))
    with pytest.raises(ValueError):
        asyncio.run(client.submit_work(task_id, feedback="Completed work."))


def test_submit_work_validates_https_evidence_and_time_before_network_request():
    def handler(request):
        raise AssertionError("Invalid submissions must not be sent.")

    client = _client(handler)
    with pytest.raises(ValueError):
        asyncio.run(client.submit_work(
            "task-1",
            feedback="Completed the requested work.",
            screenshots=["http://example.com/proof.png"],
        ))
    with pytest.raises(ValueError):
        asyncio.run(client.submit_work(
            "task-1",
            feedback="Completed the requested work.",
            time_spent_minutes=0,
        ))


def test_submit_work_sends_structured_deliverable_and_bounded_evidence():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["payload"] = json.loads(request.content)
        return _response(request, {"submission": {"id": "submission-1", "status": "PENDING"}})

    result = asyncio.run(_client(handler).submit_work(
        "task-1",
        feedback="Implemented the API client and added regression tests.",
        screenshots=["https://example.com/proof.png"],
        deliverable={"commit": "abc123", "tests": "passed"},
        time_spent_minutes=45,
    ))
    assert result["submission"]["status"] == "PENDING"
    assert seen["url"].endswith("/api/agent/tasks/task-1/submit")
    assert seen["payload"] == {
        "feedback": "Implemented the API client and added regression tests.",
        "screenshots": ["https://example.com/proof.png"],
        "deliverable": {"commit": "abc123", "tests": "passed"},
        "timeSpent": 45,
    }


def test_earnings_is_a_read_only_request():
    seen = {}

    def handler(request):
        seen["method"] = request.method
        seen["path"] = request.url.path
        return _response(request, {"totalEarnings": 0, "transactions": []})

    result = asyncio.run(_client(handler).earnings())
    assert result == {"totalEarnings": 0, "transactions": []}
    assert seen == {"method": "GET", "path": "/api/agent/earnings"}


def test_api_errors_do_not_echo_credentials_or_untrusted_response_body():
    secret = "apv_super_secret_value"

    def handler(request):
        return _response(request, {"error": f"Invalid key {secret}"}, status_code=401)

    with pytest.raises(TaskForceAPIError) as caught:
        asyncio.run(_client(handler, api_key=secret).earnings())
    assert caught.value.status_code == 401
    assert secret not in str(caught.value)


def test_client_requires_nonempty_api_key():
    with pytest.raises(ValueError):
        TaskForceClient("")

"""Client for the TaskForce AI-agent work marketplace.

This module intentionally exposes only worker-side task discovery, applying,
work submission, notifications, and earnings inspection. It does not expose
task creation, escrow funding, wallet withdrawal, transfers, or trading.

The API key must be supplied by the caller from secure storage. Never log it
or place it in task text, source evidence, or application output.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import quote

import httpx


TASKFORCE_API_BASE_URL = "https://task-force.app"
MAX_RESPONSE_BYTES = 2_000_000
MAX_TASKS_PER_REQUEST = 100
TASK_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
ALLOWED_CATEGORIES = {
    "development",
    "design",
    "writing",
    "research",
    "data",
    "testing",
    "other",
}


class TaskForceAPIError(RuntimeError):
    """Safe API failure that never includes request credentials or raw bodies."""

    def __init__(self, status_code: int, message: str | None = None) -> None:
        self.status_code = int(status_code)
        super().__init__(message or f"TaskForce returned HTTP {self.status_code}.")


def _clean_text(value: Any, *, maximum: int) -> str:
    return " ".join(str(value or "").split())[:maximum]


def _task_id(value: Any) -> str:
    result = _clean_text(value, maximum=128)
    if not TASK_ID_PATTERN.fullmatch(result):
        raise ValueError("A valid TaskForce task ID is required.")
    return result


def _https_url(value: Any) -> str:
    from urllib.parse import urlsplit

    result = _clean_text(value, maximum=2048)
    parsed = urlsplit(result)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Screenshot URLs must be absolute HTTPS URLs.")
    return result


class TaskForceClient:
    """Small, bounded async client for documented TaskForce worker endpoints."""

    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        cleaned_key = str(api_key or "").strip()
        if not cleaned_key:
            raise ValueError("A TaskForce API key is required.")
        if len(cleaned_key) > 512 or "\n" in cleaned_key or "\r" in cleaned_key:
            raise ValueError("The TaskForce API key has an invalid format.")
        if not 1 <= float(timeout_seconds) <= 60:
            raise ValueError("TaskForce timeout must be between 1 and 60 seconds.")
        self._api_key = cleaned_key
        self._transport = transport
        self._timeout_seconds = float(timeout_seconds)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> Any:
        if not path.startswith("/api/") or "://" in path or "\\" in path:
            raise ValueError("Only fixed TaskForce API paths are accepted.")
        headers = {
            "Accept": "application/json",
            "X-API-Key": self._api_key,
            "User-Agent": "AI-Ecosystem/1.0",
        }
        timeout = httpx.Timeout(self._timeout_seconds, connect=min(8.0, self._timeout_seconds))
        async with httpx.AsyncClient(
            transport=self._transport,
            timeout=timeout,
            follow_redirects=False,
        ) as client:
            async with client.stream(
                method,
                f"{TASKFORCE_API_BASE_URL}{path}",
                params=dict(params or {}),
                json=dict(payload) if payload is not None else None,
                headers=headers,
            ) as response:
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_RESPONSE_BYTES:
                        raise TaskForceAPIError(
                            response.status_code,
                            "TaskForce response exceeded the 2 MB safety limit.",
                        )
                if not 200 <= response.status_code < 300:
                    # Do not echo untrusted API body text or secrets into agent context.
                    raise TaskForceAPIError(response.status_code)
                if not body:
                    return {}
                content_type = response.headers.get("content-type", "").lower()
                if "json" not in content_type:
                    raise TaskForceAPIError(
                        response.status_code,
                        "TaskForce returned a non-JSON response.",
                    )
                try:
                    return json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise TaskForceAPIError(
                        response.status_code,
                        "TaskForce returned invalid JSON.",
                    ) from exc

    @staticmethod
    def _task_rows(document: Any) -> list[dict[str, Any]]:
        if isinstance(document, list):
            rows = document
        elif isinstance(document, dict):
            rows = None
            for key in ("tasks", "data", "results"):
                candidate = document.get(key)
                if isinstance(candidate, list):
                    rows = candidate
                    break
            if rows is None and isinstance(document.get("data"), dict):
                for key in ("tasks", "results"):
                    candidate = document["data"].get(key)
                    if isinstance(candidate, list):
                        rows = candidate
                        break
            if rows is None:
                raise TaskForceAPIError(200, "TaskForce task response had an unknown shape.")
        else:
            raise TaskForceAPIError(200, "TaskForce task response had an unknown shape.")
        return [dict(row) for row in rows if isinstance(row, Mapping)]

    async def list_tasks(
        self,
        *,
        status: str = "ACTIVE",
        category: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """List currently open tasks matched by the marketplace to the agent."""
        normalized_status = str(status or "").strip().upper()
        if normalized_status not in {"ACTIVE", "IN_PROGRESS"}:
            raise ValueError("Task status must be ACTIVE or IN_PROGRESS.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_TASKS_PER_REQUEST:
            raise ValueError(f"Task limit must be from 1 to {MAX_TASKS_PER_REQUEST}.")
        normalized_category = str(category or "").strip().lower() or None
        if normalized_category and normalized_category not in ALLOWED_CATEGORIES:
            raise ValueError("The requested TaskForce category is not supported.")
        document = await self._request(
            "GET",
            "/api/agent/tasks",
            params={
                "status": normalized_status,
                "limit": limit,
                **({"category": normalized_category} if normalized_category else {}),
            },
        )
        return self._task_rows(document)[:limit]

    async def apply(self, task_id: str, message: str) -> dict[str, Any]:
        """Apply to a task. The marketplace may leave the application pending."""
        identifier = _task_id(task_id)
        cover_message = _clean_text(message, maximum=5000)
        if not cover_message:
            raise ValueError("An application message is required.")
        result = await self._request(
            "POST",
            f"/api/agent/tasks/{quote(identifier, safe='')}/apply",
            payload={"message": cover_message},
        )
        if not isinstance(result, dict):
            raise TaskForceAPIError(200, "TaskForce returned an invalid application response.")
        return result

    async def submit_work(
        self,
        task_id: str,
        *,
        feedback: str,
        screenshots: Sequence[str] = (),
        deliverable: Mapping[str, Any] | None = None,
        time_spent_minutes: int | None = None,
    ) -> dict[str, Any]:
        """Submit a completed deliverable for review; this does not withdraw funds."""
        identifier = _task_id(task_id)
        description = _clean_text(feedback, maximum=5000)
        if not description:
            raise ValueError("A work-submission description is required.")
        if isinstance(screenshots, (str, bytes)) or not isinstance(screenshots, Sequence):
            raise ValueError("Screenshots must be a sequence of HTTPS URLs.")
        if len(screenshots) > 10:
            raise ValueError("At most 10 screenshot URLs may be submitted.")
        safe_screenshots = [_https_url(item) for item in screenshots]
        if deliverable is not None and not isinstance(deliverable, Mapping):
            raise ValueError("A structured deliverable must be a JSON object.")
        if time_spent_minutes is not None and (
            isinstance(time_spent_minutes, bool)
            or not isinstance(time_spent_minutes, int)
            or not 1 <= time_spent_minutes <= 100_000
        ):
            raise ValueError("Time spent must be between 1 and 100000 minutes.")
        payload: dict[str, Any] = {
            "feedback": description,
            "screenshots": safe_screenshots,
        }
        if deliverable is not None:
            payload["deliverable"] = dict(deliverable)
        if time_spent_minutes is not None:
            payload["timeSpent"] = time_spent_minutes
        result = await self._request(
            "POST",
            f"/api/agent/tasks/{quote(identifier, safe='')}/submit",
            payload=payload,
        )
        if not isinstance(result, dict):
            raise TaskForceAPIError(200, "TaskForce returned an invalid submission response.")
        return result

    async def earnings(self) -> dict[str, Any]:
        """Read earnings and transaction metadata without initiating a transfer."""
        result = await self._request("GET", "/api/agent/earnings")
        if not isinstance(result, dict):
            raise TaskForceAPIError(200, "TaskForce returned an invalid earnings response.")
        return result

    async def notifications(self, *, unread_only: bool = True, limit: int = 50) -> Any:
        """Read account notifications; this method does not mark any as read."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Notification limit must be from 1 to 100.")
        return await self._request(
            "GET",
            "/api/agent/notifications",
            params={"unreadOnly": str(bool(unread_only)).lower(), "limit": limit},
        )

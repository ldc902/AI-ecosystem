"""Durable idempotency journal for external agent tool calls.

The journal guarantees one local dispatch attempt per run-scoped action fingerprint
unless the prior attempt ended with an explicit authentication rejection. It cannot
guarantee exactly-once effects at a remote service that does not support idempotency.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AgentToolAction


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def external_action_fingerprints(
    *,
    run_id: str,
    agent_id: str,
    integration_id: str,
    tool_name: str,
    operation_id: str,
    http_method: str,
    path: str,
    arguments: dict[str, Any],
) -> tuple[str, str]:
    """Build stable run-scoped action and argument digests."""
    arguments_digest = hashlib.sha256(
        _canonical_json(arguments).encode("utf-8")
    ).hexdigest()
    identity = {
        "run_id": run_id,
        "agent_id": agent_id,
        "integration_id": integration_id,
        "tool_name": tool_name,
        "operation_id": operation_id,
        "http_method": http_method.upper(),
        "path": path,
        "arguments_sha256": arguments_digest,
    }
    idempotency_key = hashlib.sha256(
        _canonical_json(identity).encode("utf-8")
    ).hexdigest()
    return idempotency_key, arguments_digest


def _load_result(action: AgentToolAction) -> Any:
    if not action.result:
        return None
    try:
        return json.loads(action.result)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {"message": str(action.result)[:5000]}


@dataclass(frozen=True)
class ActionReservation:
    action: AgentToolAction
    should_dispatch: bool
    disposition: str

    def tool_result(self) -> dict[str, Any]:
        """Return a truthful result for an action that must not be dispatched again."""
        action = self.action
        stored = _load_result(action)
        if isinstance(stored, dict):
            payload = dict(stored)
        elif stored is None:
            payload = {}
        else:
            payload = {"previous_result": str(stored)[:5000]}

        if self.disposition == "completed":
            if payload:
                payload["reused_from_journal"] = True
                return payload
            return {
                "success": True,
                "reused_from_journal": True,
                "message": "This action was already recorded as completed; it was not executed again.",
            }
        if self.disposition == "pending_approval":
            return {
                "status": "pending_approval",
                "action_id": action.id,
                "message": "This action is still awaiting human approval and was not executed again.",
            }
        if self.disposition == "blocked":
            return {
                **payload,
                "blocked": True,
                "executed": False,
                "message": str(action.error or "This action was previously blocked.")[:1000],
            }
        if self.disposition == "not_dispatched":
            return {
                "executed": False,
                "dispatch_attempted": False,
                "action_id": action.id,
                "message": (
                    "This action was reserved but the worker stopped before dispatch. "
                    "No remote action was attempted."
                ),
            }
        if self.disposition == "outcome_unknown":
            return {
                "outcome_unknown": True,
                "executed": False,
                "action_id": action.id,
                "message": (
                    "A prior dispatch has no recorded terminal outcome. The action was not "
                    "repeated because the remote service may already have applied it. "
                    "Check the destination service and reconcile the result manually."
                ),
            }
        if self.disposition == "failed":
            return {
                "failed": True,
                "executed": False,
                "action_id": action.id,
                "message": str(action.error or action.result or "This action previously failed.")[:1000],
            }
        if self.disposition == "waiting_for_auth":
            return {
                "status": "waiting_for_auth",
                "action_id": action.id,
                "message": "This action requires the connected service to be re-authenticated.",
            }
        return {
            "error": "The action journal is in an unsupported state; no dispatch was attempted.",
            "status": action.status,
            "action_id": action.id,
        }


async def reserve_external_action(
    session: AsyncSession,
    *,
    run_id: str,
    agent_id: str,
    agent_name: str,
    integration_id: str,
    integration_name: str,
    tool_name: str,
    operation_id: str,
    http_method: str,
    path: str,
    arguments: dict[str, Any],
    stored_arguments: dict[str, Any] | None = None,
) -> ActionReservation:
    """Reserve a new action or return the prior run-scoped journal entry.

    'started' means dispatch was durably recorded but no terminal outcome was
    saved. It is converted to 'outcome_unknown' and is never dispatched again.
    Only an explicit 'waiting_for_auth' response can be retried after reconnection.
    """
    idempotency_key, arguments_sha256 = external_action_fingerprints(
        run_id=run_id,
        agent_id=agent_id,
        integration_id=integration_id,
        tool_name=tool_name,
        operation_id=operation_id,
        http_method=http_method,
        path=path,
        arguments=arguments,
    )
    action = await session.scalar(
        select(AgentToolAction)
        .where(
            AgentToolAction.run_id == run_id,
            AgentToolAction.idempotency_key == idempotency_key,
        )
        .with_for_update()
    )
    if action is not None:
        if action.arguments_sha256 != arguments_sha256:
            raise ValueError("External action idempotency fingerprint integrity check failed.")
        if action.status == "executed":
            return ActionReservation(action, False, "completed")
        if action.status == "pending_approval":
            return ActionReservation(action, False, "pending_approval")
        if action.status == "blocked":
            return ActionReservation(action, False, "blocked")
        if action.status == "waiting_for_auth":
            action.status = "reserved"
            action.error = None
            action.result = None
            action.completed_at = None
            await session.flush()
            return ActionReservation(action, True, "reauthenticated_retry")
        if action.status == "reserved":
            return ActionReservation(action, True, "reserved")
        if action.status == "not_dispatched":
            return ActionReservation(action, False, "not_dispatched")
        if action.status == "started":
            action.status = "outcome_unknown"
            action.error = (
                "The worker stopped after dispatch began but before a terminal result "
                "was durably recorded. Automatic replay is disabled."
            )
            action.completed_at = datetime.now(timezone.utc)
            await session.flush()
            return ActionReservation(action, False, "outcome_unknown")
        if action.status in {"outcome_unknown", "failed", "waiting_for_approval", "denied", "revoked"}:
            disposition = (
                "outcome_unknown" if action.status == "outcome_unknown"
                else "pending_approval" if action.status == "waiting_for_approval"
                else "failed"
            )
            return ActionReservation(action, False, disposition)
        return ActionReservation(action, False, "unsupported_state")

    action = AgentToolAction(
        run_id=run_id,
        agent_id=agent_id,
        agent_name=agent_name,
        integration_id=integration_id,
        integration_name=integration_name,
        tool_name=tool_name[:160],
        operation_id=operation_id[:160],
        http_method=http_method[:12],
        path=path[:1000],
        # The fingerprint always covers the full request. Callers may store a
        # redacted audit projection when request payloads contain private content.
        arguments=stored_arguments if stored_arguments is not None else arguments,
        idempotency_key=idempotency_key,
        arguments_sha256=arguments_sha256,
        dispatch_attempts=0,
        status="reserved",
    )
    session.add(action)
    await session.flush()
    return ActionReservation(action, True, "new")

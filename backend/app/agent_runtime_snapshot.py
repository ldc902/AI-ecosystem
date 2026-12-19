"""Immutable, privacy-bounded agent configuration snapshots for durable workflow runs.

A workflow checkpoint must not silently change its instructions or model when an
agent is edited while the run is paused. This module snapshots only execution
configuration; enabled state, parent identity, provider credentials, connector
grants, and approvals remain live authorization inputs and are never restored.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable


SNAPSHOT_VERSION = 1
_RUNTIME_FIELDS = (
    "name",
    "description",
    "query",
    "model",
    "system_prompt",
    "max_tokens",
    "node_type",
    "user_question",
    "web_research_enabled",
    "max_research_searches",
    "research_instructions",
    "config",
)
_TEXT_FIELDS = (
    "name",
    "description",
    "query",
    "model",
    "system_prompt",
    "node_type",
    "research_instructions",
)


def _json_copy(value: Any, *, field: str) -> Any:
    """Copy one JSON value and reject non-finite or non-serializable state."""
    try:
        return json.loads(json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Agent runtime snapshot field '{field}' is not valid JSON.") from exc


def _canonical_digest(payload: dict) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _runtime_fields(agent: Any) -> dict:
    fields = {}
    database_defaults = {
        "max_tokens": 1200,
        "node_type": "specialist",
        "web_research_enabled": True,
        "max_research_searches": 2,
        "config": {"agent": ""},
    }
    for field in _RUNTIME_FIELDS:
        value = getattr(agent, field, None)
        # SQLAlchemy column defaults are normally materialized on INSERT, not
        # on a newly constructed ORM object. Apply the same model defaults to
        # transient/test objects so queue construction remains deterministic.
        if value is None and field in database_defaults:
            value = database_defaults[field]
        if field in _TEXT_FIELDS:
            value = str(value or "")
        elif field == "user_question":
            value = None if value is None else str(value)
        elif field in {"max_tokens", "max_research_searches"}:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"Agent runtime field '{field}' must be an integer.")
        elif field == "web_research_enabled":
            if not isinstance(value, bool):
                raise ValueError("Agent runtime field 'web_research_enabled' must be boolean.")
        elif field == "config":
            if not isinstance(value, dict):
                raise ValueError("Agent runtime field 'config' must be an object.")
        fields[field] = _json_copy(value, field=field)
    return fields


def build_agent_runtime_snapshot(
    agents: Iterable[Any],
    *,
    workspace_common_context: str = "",
) -> dict:
    """Capture all run participants in a stable, integrity-checked JSON envelope."""
    entries = []
    seen_ids = set()
    for agent in agents:
        agent_id = str(getattr(agent, "id", "") or "").strip()
        if not agent_id or len(agent_id) > 36 or agent_id in seen_ids:
            raise ValueError("Agent runtime snapshots require unique, valid agent IDs.")
        seen_ids.add(agent_id)
        parent_id = getattr(agent, "parent_agent_id", None)
        entries.append({
            "agent_id": agent_id,
            "parent_agent_id": str(parent_id) if parent_id else None,
            "runtime": _runtime_fields(agent),
        })
    if not entries:
        raise ValueError("An agent runtime snapshot must include at least one agent.")
    payload = {
        "version": SNAPSHOT_VERSION,
        "workspace_common_context": str(workspace_common_context or ""),
        "agents": sorted(entries, key=lambda item: item["agent_id"]),
    }
    return {"payload": payload, "sha256": _canonical_digest(payload)}


def validate_agent_runtime_snapshot(
    snapshot: Any,
    *,
    expected_agent_ids: Iterable[str],
) -> dict:
    """Validate the snapshot digest, schema, and exact participant set."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("payload"), dict):
        raise ValueError("The saved agent runtime snapshot is missing or malformed.")
    payload = snapshot["payload"]
    if payload.get("version") != SNAPSHOT_VERSION:
        raise ValueError("The saved agent runtime snapshot version is not supported.")
    digest = str(snapshot.get("sha256") or "")
    if len(digest) != 64 or digest != _canonical_digest(payload):
        raise ValueError("The saved agent runtime snapshot integrity check failed.")
    if not isinstance(payload.get("workspace_common_context"), str):
        raise ValueError("The saved workspace agent context is malformed.")
    entries = payload.get("agents")
    if not isinstance(entries, list) or not entries:
        raise ValueError("The saved agent runtime snapshot has no participants.")

    expected = [str(item).strip() for item in expected_agent_ids]
    if any(not item for item in expected) or len(expected) != len(set(expected)):
        raise ValueError("The current workflow participant IDs are invalid.")
    by_id = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("The saved agent runtime snapshot contains a malformed participant.")
        agent_id = str(entry.get("agent_id") or "").strip()
        if not agent_id or agent_id in by_id or len(agent_id) > 36:
            raise ValueError("The saved agent runtime snapshot contains duplicate or invalid IDs.")
        runtime = entry.get("runtime")
        if not isinstance(runtime, dict) or set(runtime) != set(_RUNTIME_FIELDS):
            raise ValueError("The saved agent runtime configuration is incomplete.")
        for field in _TEXT_FIELDS:
            if not isinstance(runtime.get(field), str):
                raise ValueError(f"The saved agent runtime field '{field}' is malformed.")
        for field in ("max_tokens", "max_research_searches"):
            value = runtime.get(field)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"The saved agent runtime field '{field}' is malformed.")
        if not isinstance(runtime.get("web_research_enabled"), bool):
            raise ValueError("The saved agent runtime research setting is malformed.")
        if runtime.get("user_question") is not None and not isinstance(runtime.get("user_question"), str):
            raise ValueError("The saved agent runtime supplemental question is malformed.")
        if not isinstance(runtime.get("config"), dict):
            raise ValueError("The saved agent runtime config is malformed.")
        parent_id = entry.get("parent_agent_id")
        if parent_id is not None and (not isinstance(parent_id, str) or not parent_id.strip()):
            raise ValueError("The saved agent parent identity is malformed.")
        by_id[agent_id] = entry

    if set(by_id) != set(expected):
        raise ValueError("The saved agent runtime snapshot does not match the workflow participants.")
    return payload


def apply_agent_runtime_snapshot(agent: Any, entry: dict) -> None:
    """Apply saved execution fields without changing live identity or permissions."""
    agent_id = str(getattr(agent, "id", "") or "")
    if agent_id != str(entry.get("agent_id") or ""):
        raise ValueError("An agent runtime snapshot cannot be applied to a different agent.")
    current_parent = getattr(agent, "parent_agent_id", None)
    saved_parent = entry.get("parent_agent_id")
    current_parent = str(current_parent) if current_parent else None
    if current_parent != saved_parent:
        raise ValueError("The agent's parent identity changed while the workflow was paused.")
    runtime = entry["runtime"]
    for field in _RUNTIME_FIELDS:
        setattr(agent, field, _json_copy(runtime[field], field=field))

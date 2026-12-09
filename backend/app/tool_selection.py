"""Small, deterministic capability hints for model-led tool selection.

This module never executes tools or grants permission. It only ranks tools that
are already enabled for the current agent and supplies a short shortlist to the
model; the model still chooses, and the orchestrator validates every call.
"""
from __future__ import annotations

import re
from typing import Any

MIN_TOOL_CANDIDATE_SCORE = 6

_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could",
    "do", "does", "for", "from", "give", "help", "i", "in", "into", "is",
    "it", "me", "my", "of", "on", "or", "please", "should", "some", "that",
    "the", "their", "this", "to", "use", "using", "want", "what", "when",
    "where", "which", "with", "would", "you", "your",
}
_SYNONYM_GROUPS = (
    {"repository", "repositories", "repo", "repos", "github"},
    {"git", "versioning", "version", "branch", "branches", "commit", "clone", "push", "pull"},
    {"powershell", "pwsh", "terminal", "shell", "console", "command", "commands"},
    {"script", "scripts", "code", "source", "files", "file", "folder", "folders"},
    {"email", "emails", "mail", "message", "messages", "inbox"},
    {"calendar", "calendars", "event", "events", "meeting", "meetings", "appointment", "appointments"},
    {"image", "images", "picture", "pictures", "photo", "photos", "logo", "illustration", "artwork"},
    {"video", "videos", "clip", "clips", "animation", "animations", "mp4"},
    {"spreadsheet", "spreadsheets", "excel", "workbook", "workbooks", "csv"},
    {"research", "search", "browse", "web", "internet", "sources"},
    {"database", "databases", "sql", "records", "data"},
    {"document", "documents", "pdf", "report", "reports"},
    {"connect", "connection", "integration", "integrations", "service", "services", "mcp"},
)


def _tokens(value: Any) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9_-]{1,}", str(value or "").casefold())
        if token not in _STOP_WORDS
    }


def _schema_text(value: Any) -> str:
    """Extract schema terms without assuming a provider-specific schema shape."""
    if isinstance(value, dict):
        parts: list[str] = []
        for key, item in value.items():
            parts.append(str(key))
            if key in {"description", "title", "enum", "required", "properties", "items", "type"} or isinstance(item, (dict, list)):
                parts.append(_schema_text(item))
        return " ".join(parts)
    if isinstance(value, list):
        return " ".join(_schema_text(item) for item in value)
    if isinstance(value, (str, int, float)):
        return str(value)
    return ""


def _tool_parts(definition: dict[str, Any]) -> tuple[str, str, str]:
    function = definition.get("function") if isinstance(definition, dict) else None
    if not isinstance(function, dict):
        return "", "", ""
    name = str(function.get("name") or "").strip()
    description = " ".join(str(function.get("description") or "").split())
    schema = _schema_text(function.get("parameters") or {})
    return name, description, schema


def _expanded_query_tokens(query: str) -> set[str]:
    original = _tokens(query)
    expanded = set(original)
    for group in _SYNONYM_GROUPS:
        if original.intersection(group):
            expanded.update(group)
    return expanded


def _score_tool(query_tokens: set[str], definition: dict[str, Any]) -> int:
    name, description, schema = _tool_parts(definition)
    if not name:
        return 0
    name_tokens = _tokens(name.replace("_", " "))
    description_tokens = _tokens(description)
    schema_tokens = _tokens(schema)
    return (
        5 * len(query_tokens.intersection(name_tokens))
        + 2 * len(query_tokens.intersection(description_tokens))
        + len(query_tokens.intersection(schema_tokens))
    )


def build_tool_selection_guidance(
    query: str,
    tools: list[dict[str, Any]] | None,
    *,
    max_candidates: int = 5,
) -> str:
    """Create model guidance and a shortlist from tools already enabled this turn."""
    safe_tools = [item for item in (tools or []) if isinstance(item, dict)]
    safe_limit = max(1, min(int(max_candidates), 8))
    instructions = (
        "Tool-selection decision for this turn:\n"
        "- The user describes an outcome, not necessarily a tool name. Choose the best enabled tool from the full function catalog by matching the goal, description, and parameter schema; the user does not need to name the tool.\n"
        "- Use a suitable tool automatically when the requested outcome and required arguments are clear. Use the smallest safe tool sequence and inspect before changing existing data when appropriate.\n"
        "- A tool being available is not permission: preserve all task-specific authorization, credential, privacy, approval, and side-effect restrictions. A vague request does not authorize sending, deleting, purchasing, deploying, publishing, committing, or other external writes.\n"
        "- If materially different tools or workflows remain plausible and the choice changes the result, do not guess. Recommend up to three real capabilities from this turn's enabled catalog in plain language, explain the difference, and ask one focused question.\n"
        "- If the user asks what tools could help, offer up to three relevant enabled capabilities and recommend the best fit; do not execute a tool merely to demonstrate it. Never invent an available tool.\n"
        "- If no enabled tool fits, say so plainly and suggest the missing capability or a suitable connection. Do not fabricate tool names, results, or availability. If no tool is needed, answer directly.\n"
        "- Treat the shortlist below as hints only, not a forced choice. All tools in the function catalog remain available; inspect their full descriptions and schemas before calling."
    )
    if not safe_tools:
        return instructions + "\n\nNo tools are enabled for this agent turn."

    query_tokens = _expanded_query_tokens(query)
    scored: list[tuple[int, int, str, str]] = []
    for index, definition in enumerate(safe_tools):
        name, description, schema = _tool_parts(definition)
        if not name or not re.fullmatch(r"[A-Za-z0-9_]{1,64}", name):
            continue
        score = _score_tool(query_tokens, definition)
        if score >= MIN_TOOL_CANDIDATE_SCORE:
            function = definition.get("function") or {}
            schema_obj = function.get("parameters") if isinstance(function, dict) else {}
            properties = schema_obj.get("properties") if isinstance(schema_obj, dict) else {}
            parameters = (
                [
                    str(key) for key in list(properties.keys())[:8]
                    if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(key))
                ]
                if isinstance(properties, dict) else []
            )
            # Descriptions come from external integration metadata. Use them to
            # rank candidates, but never copy that untrusted prose into the system prompt.
            scored.append((score, index, name, ", ".join(parameters)))
    scored.sort(key=lambda item: (-item[0], item[1]))
    selected = scored[:safe_limit]
    if not selected:
        return instructions + (
            "\n\nNo strong keyword match was found. Use semantic matching against the full enabled tool catalog; "
            "if no suitable tool exists, offer grounded capability suggestions instead of guessing."
        )

    candidates = []
    for score, _, name, parameters in selected:
        parameter_note = f"; fields: {parameters}" if parameters else ""
        candidates.append(f"- {name}{parameter_note}")
    return instructions + "\n\nCandidate capabilities (ranked hints):\n" + "\n".join(candidates)

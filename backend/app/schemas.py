import hashlib
import ipaddress
import json
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.currency import normalize_currency_code


PROVIDER_PREFIX_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,79}$")


def _clean_text(value: str, field_name: str, minimum: int = 1) -> str:
    cleaned = value.strip()
    if len(cleaned) < minimum:
        raise ValueError(f"{field_name} must contain at least {minimum} non-space characters.")
    return cleaned


def _validate_api_base(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = urlsplit(cleaned)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("API base must be a valid absolute HTTP or HTTPS URL.") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("API base must be an absolute HTTP or HTTPS URL.")
    if parsed.username or parsed.password:
        raise ValueError("Do not put credentials in the API base URL; use the API key field.")
    if parsed.query or parsed.fragment:
        raise ValueError("API base must not contain a query string or fragment.")
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("API base contains an invalid port.")
    return cleaned.rstrip("/")


def _validate_api_key(value: str | None) -> str | None:
    if value is not None and not value.strip():
        raise ValueError("API key cannot be blank. Use the clear-key action to remove a saved key.")
    return value


def _validate_model_identifier(value: str) -> str:
    cleaned = value.strip()
    prefix, separator, model_name = cleaned.partition("/")
    if not separator or not PROVIDER_PREFIX_PATTERN.fullmatch(prefix) or not model_name.strip():
        raise ValueError("Use provider-prefix/model-id with a lowercase provider prefix; the model ID may itself contain slashes.")
    return cleaned


class ProviderCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    # Generated from the display name when omitted by the UI. Kept in the
    # request schema for clients that need to provide an explicit LiteLLM prefix.
    provider_type: str = Field(default="", pattern=r"^[a-z][a-z0-9_]{1,79}$")
    api_base: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=4096)
    enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def derive_provider_prefix(cls, value):
        if isinstance(value, dict) and not value.get("provider_type"):
            name = str(value.get("name") or "").strip().lower()
            prefix = re.sub(r"[^a-z0-9]+", "_", name).strip("_")[:80]
            value = {**value, "provider_type": prefix}
        return value

    @field_validator("name")
    @classmethod
    def name_is_not_blank(cls, value: str) -> str:
        return _clean_text(value, "Provider name", 2)

    @field_validator("api_base")
    @classmethod
    def api_base_is_valid(cls, value: str | None) -> str | None:
        return _validate_api_base(value)

    @field_validator("api_key")
    @classmethod
    def api_key_is_not_blank(cls, value: str | None) -> str | None:
        return _validate_api_key(value)


class ProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    api_base: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def name_is_not_blank(cls, value: str | None) -> str | None:
        return _clean_text(value, "Provider name", 2) if value is not None else None

    @field_validator("api_base")
    @classmethod
    def api_base_is_valid(cls, value: str | None) -> str | None:
        return _validate_api_base(value)

    @field_validator("api_key")
    @classmethod
    def api_key_is_not_blank(cls, value: str | None) -> str | None:
        return _validate_api_key(value)

    @model_validator(mode="after")
    def validate_update(self):
        for field_name in ("name", "enabled"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        if self.clear_api_key and self.api_key is not None:
            raise ValueError("Provide api_key or clear_api_key, not both.")
        return self


class ProviderOut(BaseModel):
    id: str
    provider_type: str
    name: str
    api_base: str | None
    enabled: bool
    has_api_key: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class AgentConfig(BaseModel):
    """Persistent defaults applied to every run of an agent."""

    agent: str = Field(default="", max_length=12000)

    @field_validator("agent")
    @classmethod
    def clean_default_context(cls, value: str) -> str:
        return value.strip()


class AgentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    query: str = Field(default="", max_length=20000)
    model: str = Field(min_length=3, max_length=240)
    system_prompt: str = Field(min_length=8, max_length=12000)
    max_tokens: int = Field(default=1200, ge=128, le=4096)
    web_research_enabled: bool = True
    max_research_searches: int = Field(default=2, ge=1, le=4)
    research_instructions: str = Field(default="", max_length=2000)
    config: AgentConfig = Field(default_factory=AgentConfig)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def agent_name_is_normalized(cls, value: str) -> str:
        return _clean_text(" ".join(value.split()), "Agent name", 2)

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="before")
    @classmethod
    def provide_legacy_query_when_omitted(cls, value):
        # Older API clients may omit a per-box query. Use config.agent as the
        # optional focus; the display-only description is never task context.
        if isinstance(value, dict) and not str(value.get("query") or "").strip():
            config = value.get("config")
            if isinstance(config, dict):
                default_context = config.get("agent", "")
            else:
                default_context = getattr(config, "agent", "")
            default_context = " ".join(str(default_context or "").split())
            task = "Perform the task described in the workflow context."
            if default_context:
                task += f" Focus: {default_context}"
            value = {**value, "query": task}
        return value

    @field_validator("query")
    @classmethod
    def query_is_not_blank(cls, value: str) -> str:
        return _clean_text(value, "Agent query", 2)

    @field_validator("model")
    @classmethod
    def model_has_provider_prefix(cls, value: str) -> str:
        return _validate_model_identifier(value)

    @field_validator("system_prompt")
    @classmethod
    def prompt_is_not_blank(cls, value: str) -> str:
        return _clean_text(value, "System prompt", 8)

    @field_validator("research_instructions")
    @classmethod
    def clean_research_instructions(cls, value: str) -> str:
        return value.strip()


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    query: str | None = Field(default=None, min_length=2, max_length=20000)
    model: str | None = Field(default=None, min_length=3, max_length=240)
    system_prompt: str | None = Field(default=None, min_length=8, max_length=12000)
    max_tokens: int | None = Field(default=None, ge=128, le=4096)
    web_research_enabled: bool | None = None
    max_research_searches: int | None = Field(default=None, ge=1, le=4)
    research_instructions: str | None = Field(default=None, max_length=2000)
    config: AgentConfig | None = None
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def agent_name_is_normalized(cls, value: str | None) -> str | None:
        return _clean_text(" ".join(value.split()), "Agent name", 2) if value is not None else None

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @field_validator("query")
    @classmethod
    def query_is_not_blank(cls, value: str | None) -> str | None:
        return _clean_text(value, "Agent query", 2) if value is not None else None

    @field_validator("model")
    @classmethod
    def model_has_provider_prefix(cls, value: str | None) -> str | None:
        return _validate_model_identifier(value) if value is not None else None

    @field_validator("system_prompt")
    @classmethod
    def prompt_is_not_blank(cls, value: str | None) -> str | None:
        return _clean_text(value, "System prompt", 8) if value is not None else None

    @field_validator("research_instructions")
    @classmethod
    def clean_research_instructions(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def reject_null_for_required_fields(self):
        for field_name in (
            "name",
            "description",
            "query",
            "model",
            "system_prompt",
            "max_tokens",
            "web_research_enabled",
            "max_research_searches",
            "research_instructions",
            "config",
            "enabled",
        ):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class AgentOut(BaseModel):
    id: str
    parent_agent_id: str | None = None
    name: str
    description: str
    query: str
    model: str
    system_prompt: str
    max_tokens: int
    web_research_enabled: bool
    max_research_searches: int
    research_instructions: str
    config: AgentConfig
    enabled: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class WorkspaceAgentConfigurationUpdate(BaseModel):
    """Optional workspace-wide context; an omitted or blank value disables it."""

    common_context: str = Field(default="", max_length=12000)

    @field_validator("common_context")
    @classmethod
    def clean_common_context(cls, value: str) -> str:
        return value.strip()


class WorkspaceAgentConfigurationOut(BaseModel):
    id: str
    common_context: str
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)


MAX_WORKFLOW_AGENTS = 64
MAX_WORKFLOW_CONNECTIONS = MAX_WORKFLOW_AGENTS * (MAX_WORKFLOW_AGENTS - 1) // 2


class WorkflowConnection(BaseModel):
    """A directed link from one agent's right output port to another's left input port."""

    source_id: str = Field(min_length=1, max_length=36)
    source_port: Literal["output"] = "output"
    target_id: str = Field(min_length=1, max_length=36)
    target_port: Literal["input"] = "input"

    @field_validator("source_id", "target_id")
    @classmethod
    def connection_ids_are_nonblank(cls, value: str) -> str:
        return _clean_text(value, "Connection agent ID")


def _require_acyclic_workflow_connections(
    node_ids: list[str],
    connections: list[WorkflowConnection],
) -> None:
    """Reject directed cycles before a workflow diagram or run is persisted."""
    adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
    indegree = {node_id: 0 for node_id in node_ids}
    for connection in connections:
        source_id = connection.source_id
        target_id = connection.target_id
        if source_id not in adjacency or target_id not in adjacency:
            # Reference validation reports the more useful missing-node error.
            continue
        adjacency[source_id].append(target_id)
        indegree[target_id] += 1

    ready = [node_id for node_id in node_ids if indegree[node_id] == 0]
    cursor = 0
    visited = 0
    while cursor < len(ready):
        current_id = ready[cursor]
        cursor += 1
        visited += 1
        for target_id in adjacency[current_id]:
            indegree[target_id] -= 1
            if indegree[target_id] == 0:
                ready.append(target_id)

    if visited != len(node_ids):
        raise ValueError("Workflow arrows cannot contain a cycle.")


class WorkflowDiagramPosition(BaseModel):
    x: float = Field(ge=0, le=100000, allow_inf_nan=False)
    y: float = Field(ge=0, le=100000, allow_inf_nan=False)


class WorkflowDiagramUpdate(BaseModel):
    node_ids: list[str] = Field(default_factory=list, max_length=MAX_WORKFLOW_AGENTS)
    positions: dict[str, WorkflowDiagramPosition] = Field(default_factory=dict, max_length=MAX_WORKFLOW_AGENTS)
    scales: dict[str, float] = Field(default_factory=dict, max_length=MAX_WORKFLOW_AGENTS)
    connections: list[WorkflowConnection] = Field(default_factory=list, max_length=MAX_WORKFLOW_CONNECTIONS)
    auto_spawn_enabled: bool = True
    operating_mode: Literal["supervised", "unsupervised"] = "unsupervised"

    @field_validator("node_ids")
    @classmethod
    def diagram_node_ids_are_unique_and_nonblank(cls, value: list[str]) -> list[str]:
        cleaned = [_clean_text(item, "Diagram agent ID") for item in value]
        if any(len(item) > 36 for item in cleaned):
            raise ValueError("Diagram agent IDs cannot exceed 36 characters.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("A box can only appear once in the saved diagram.")
        return cleaned

    @field_validator("scales")
    @classmethod
    def diagram_scales_are_bounded(cls, value: dict[str, float]) -> dict[str, float]:
        for agent_id, scale in value.items():
            if not agent_id.strip() or not isinstance(scale, (int, float)) or not 0.7 <= scale <= 1.5:
                raise ValueError("Each diagram box scale must be between 0.7 and 1.5.")
        return value

    @model_validator(mode="after")
    def validate_diagram_references(self):
        selected = set(self.node_ids)
        if not set(self.positions).issubset(selected):
            raise ValueError("Every saved box position must belong to a box in the diagram.")
        if not set(self.scales).issubset(selected):
            raise ValueError("Every saved box size must belong to a box in the diagram.")
        seen: set[tuple[str, str]] = set()
        for connection in self.connections:
            pair = (connection.source_id, connection.target_id)
            if connection.source_id not in selected or connection.target_id not in selected:
                raise ValueError("Every saved arrow must connect boxes in the diagram.")
            if connection.source_id == connection.target_id:
                raise ValueError("A box cannot connect to itself.")
            if pair in seen:
                raise ValueError("Duplicate arrows are not allowed.")
            seen.add(pair)
        _require_acyclic_workflow_connections(self.node_ids, self.connections)
        return self


class WorkflowDiagramOut(BaseModel):
    node_ids: list[str]
    positions: dict[str, WorkflowDiagramPosition]
    scales: dict[str, float]
    connections: list[WorkflowConnection]
    auto_spawn_enabled: bool = True
    operating_mode: Literal["supervised", "unsupervised"] = "unsupervised"
    updated_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


class WorkflowHandoffContext(BaseModel):
    """One attributable item of workflow-shared context."""

    kind: Literal[
        "upstream",
        "workflow_context",
        "research_queries",
        "research_evidence",
        "execution_plan",
        "execution_status",
    ]
    source_agent_id: str | None = Field(default=None, min_length=1, max_length=36)
    source_agent_name: str | None = Field(default=None, min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=16000)

    @model_validator(mode="after")
    def validate_context_provenance(self):
        has_source_id = self.source_agent_id is not None
        has_source_name = self.source_agent_name is not None
        if has_source_id != has_source_name:
            raise ValueError("Handoff context source ID and name must be supplied together.")
        if self.kind == "upstream" and not has_source_id:
            raise ValueError("Upstream handoff context must identify its source agent.")
        if self.kind != "upstream" and has_source_id:
            raise ValueError("Only upstream handoff context may identify a source agent.")
        return self


class WorkflowHandoffPrivacy(BaseModel):
    classification: Literal["workflow_shared"] = "workflow_shared"
    excluded_private_data: list[
        Literal[
            "private_agent_configuration",
            "system_prompt",
            "private_repository_content",
            "private_working_memory",
            "raw_tool_transcripts",
            "credentials",
        ]
    ] = Field(default_factory=lambda: [
        "private_agent_configuration",
        "system_prompt",
        "private_repository_content",
        "private_working_memory",
        "raw_tool_transcripts",
        "credentials",
    ])

    @model_validator(mode="after")
    def require_privacy_exclusions(self):
        required = {
            "private_agent_configuration",
            "system_prompt",
            "private_repository_content",
            "private_working_memory",
            "raw_tool_transcripts",
            "credentials",
        }
        if not required.issubset(set(self.excluded_private_data)):
            raise ValueError("Workflow handoff privacy policy must exclude every private data class.")
        return self


class WorkflowHandoffEnvelope(BaseModel):
    """Versioned durable handoff delivered only to the producer's direct successors."""

    version: Literal[1] = 1
    handoff_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=36)
    source_agent_id: str = Field(min_length=1, max_length=36)
    source_agent_name: str = Field(min_length=1, max_length=120)
    recipient_agent_ids: list[str] = Field(default_factory=list, max_length=MAX_WORKFLOW_AGENTS)
    query: str = Field(min_length=1, max_length=12000)
    context: list[WorkflowHandoffContext] = Field(default_factory=list, max_length=128)
    response: str = Field(max_length=40000)
    memory: str = Field(default="", max_length=15000)
    privacy: WorkflowHandoffPrivacy = Field(default_factory=WorkflowHandoffPrivacy)
    rendered: str = Field(min_length=1, max_length=100000)
    created_at: datetime

    @field_validator("recipient_agent_ids")
    @classmethod
    def recipient_ids_are_unique_and_bounded(cls, value: list[str]) -> list[str]:
        if any(not item.strip() or len(item) > 36 for item in value):
            raise ValueError("Handoff recipient IDs must be nonblank agent IDs.")
        if len(value) != len(set(value)):
            raise ValueError("Handoff recipient IDs must be unique.")
        return value

    @model_validator(mode="after")
    def source_cannot_be_a_recipient(self):
        if self.source_agent_id in self.recipient_agent_ids:
            raise ValueError("A handoff cannot be sent back to its source agent.")
        return self


class WorkflowHandoffOut(BaseModel):
    """Owner-inspectable handoff record without the duplicate prompt-rendered copy."""

    version: Literal[1] = 1
    handoff_id: str = Field(min_length=1, max_length=128)
    run_id: str = Field(min_length=1, max_length=36)
    source_agent_id: str = Field(min_length=1, max_length=36)
    source_agent_name: str = Field(min_length=1, max_length=120)
    recipient_agent_ids: list[str] = Field(default_factory=list, max_length=MAX_WORKFLOW_AGENTS)
    query: str = Field(min_length=1, max_length=12000)
    context: list[WorkflowHandoffContext] = Field(default_factory=list, max_length=128)
    response: str = Field(max_length=40000)
    memory: str = Field(default="", max_length=15000)
    privacy: WorkflowHandoffPrivacy = Field(default_factory=WorkflowHandoffPrivacy)
    created_at: datetime


class WorkflowSessionHandoffOut(BaseModel):
    """A structured handoff attributed to its originating run in a session."""

    run_id: str = Field(min_length=1, max_length=36)
    run_prompt: str = Field(max_length=2000)
    run_created_at: datetime
    handoff: WorkflowHandoffOut


class RunCreate(BaseModel):
    agent_ids: list[str] = Field(min_length=1, max_length=MAX_WORKFLOW_AGENTS)
    # Invocation-scoped task inputs override saved defaults without mutating agent configuration.
    agent_queries: dict[str, str] = Field(default_factory=dict, max_length=MAX_WORKFLOW_AGENTS)
    # None preserves compatibility with older clients that sent an ordered chain.
    # New diagram clients always send the explicit list, including an empty list.
    connections: list[WorkflowConnection] | None = Field(default=None, max_length=MAX_WORKFLOW_CONNECTIONS)
    # Reuse this key to isolate memory across multiple runs in one user flow.
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    # Accepted for older clients; current workflow execution uses each Agent.max_tokens.
    max_tokens: int = Field(default=1200, ge=64, le=4096)
    # API/scheduled-workflow compatibility defaults to unsupervised; the primary UI defaults to supervised.
    operating_mode: Literal["supervised", "unsupervised"] = "unsupervised"
    allow_auto_spawn: bool = True
    user_feedback: str | None = Field(default=None, max_length=12000)
    # Only direct recipients see the feedback; downstream agents receive their
    # updated handoffs through the ordinary workflow graph.
    user_feedback_target_agent_ids: list[str] = Field(default_factory=list, max_length=64)

    @field_validator("session_id")
    @classmethod
    def session_id_is_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _clean_text(value, "Session ID")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", normalized):
            raise ValueError("Session ID may contain only letters, numbers, periods, underscores, colons, and hyphens.")
        return normalized

    @field_validator("agent_queries")
    @classmethod
    def agent_queries_are_nonblank_and_bounded(cls, value: dict[str, str]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for agent_id, query in value.items():
            normalized_id = str(agent_id).strip()
            if not normalized_id or len(normalized_id) > 36:
                raise ValueError("Invocation query keys must be valid agent IDs.")
            if not isinstance(query, str):
                raise ValueError("Every invocation query must be text.")
            normalized_query = query.strip()
            if not normalized_query or len(normalized_query) > 20000:
                raise ValueError("Every invocation query must contain 1-20000 characters.")
            cleaned[normalized_id] = normalized_query
        return cleaned

    @field_validator("agent_ids")
    @classmethod
    def agent_ids_are_unique_and_nonblank(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("Agent IDs cannot be blank.")
        if any(len(item) > 36 for item in value):
            raise ValueError("Agent IDs cannot exceed 36 characters.")
        if len(set(value)) != len(value):
            raise ValueError("An agent can only appear once in a workflow.")
        return value

    @model_validator(mode="after")
    def validate_workflow_connections(self):
        allowed = set(self.agent_ids)
        if not set(self.agent_queries).issubset(allowed):
            raise ValueError("Invocation queries can only target agents included in this run.")
        targets = self.user_feedback_target_agent_ids
        if any(not str(item).strip() for item in targets):
            raise ValueError("Revision feedback target agent IDs cannot be blank.")
        if len(set(targets)) != len(targets):
            raise ValueError("Revision feedback target agent IDs must be unique.")
        if not set(targets).issubset(allowed):
            raise ValueError("Revision feedback can only target agents in this workflow.")
        if self.connections is None:
            return self
        seen: set[tuple[str, str]] = set()
        for connection in self.connections:
            pair = (connection.source_id, connection.target_id)
            if connection.source_id not in allowed or connection.target_id not in allowed:
                raise ValueError("Every arrow must connect boxes included in this workflow.")
            if connection.source_id == connection.target_id:
                raise ValueError("A box cannot connect to itself.")
            if pair in seen:
                raise ValueError("Duplicate arrows are not allowed.")
            seen.add(pair)
        _require_acyclic_workflow_connections(self.agent_ids, self.connections)
        return self


class IndependentAgentRunCreate(BaseModel):
    """One agent's fresh task input, independent of its saved default query."""

    query: str = Field(min_length=1, max_length=20000)
    session_id: str | None = Field(default=None, min_length=1, max_length=128)
    operating_mode: Literal["supervised", "unsupervised"] = "unsupervised"
    allow_auto_spawn: bool = True

    @field_validator("query")
    @classmethod
    def independent_query_is_clean(cls, value: str) -> str:
        return _clean_text(value, "Agent task query")

    @field_validator("session_id")
    @classmethod
    def independent_session_id_is_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _clean_text(value, "Session ID")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", normalized):
            raise ValueError("Session ID may contain only letters, numbers, periods, underscores, colons, and hyphens.")
        return normalized


class WorkflowExecutionSnapshot(BaseModel):
    """Integrity-checked immutable base graph captured when a workflow run is queued."""

    version: Literal[1] = 1
    run_id: str = Field(min_length=1, max_length=36)
    agent_ids: list[str] = Field(min_length=1, max_length=MAX_WORKFLOW_AGENTS)
    connections: list[WorkflowConnection] = Field(default_factory=list, max_length=MAX_WORKFLOW_CONNECTIONS)
    operating_mode: Literal["supervised", "unsupervised"]
    allow_auto_spawn: bool
    created_at: datetime
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @staticmethod
    def _digest_payload(
        *,
        version: int,
        run_id: str,
        agent_ids: list[str],
        connections: list[WorkflowConnection],
        operating_mode: str,
        allow_auto_spawn: bool,
        created_at: datetime,
    ) -> str:
        canonical = {
            "version": version,
            "run_id": run_id,
            "agent_ids": list(agent_ids),
            "connections": [item.model_dump(mode="json") for item in connections],
            "operating_mode": operating_mode,
            "allow_auto_spawn": allow_auto_spawn,
            "created_at": created_at.isoformat(timespec="microseconds"),
        }
        encoded = json.dumps(
            canonical,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @classmethod
    def from_request(
        cls,
        run_id: str,
        request: RunCreate,
        *,
        created_at: datetime | None = None,
    ) -> "WorkflowExecutionSnapshot":
        edges = (
            list(request.connections)
            if request.connections is not None
            else [
                WorkflowConnection(
                    source_id=request.agent_ids[index],
                    target_id=request.agent_ids[index + 1],
                )
                for index in range(len(request.agent_ids) - 1)
            ]
        )
        timestamp = created_at or datetime.now(timezone.utc)
        digest = cls._digest_payload(
            version=1,
            run_id=run_id,
            agent_ids=request.agent_ids,
            connections=edges,
            operating_mode=request.operating_mode,
            allow_auto_spawn=request.allow_auto_spawn,
            created_at=timestamp,
        )
        return cls(
            version=1,
            run_id=run_id,
            agent_ids=list(request.agent_ids),
            connections=edges,
            operating_mode=request.operating_mode,
            allow_auto_spawn=request.allow_auto_spawn,
            created_at=timestamp,
            digest=digest,
        )

    @model_validator(mode="after")
    def validate_snapshot_integrity(self):
        if len(self.agent_ids) != len(set(self.agent_ids)):
            raise ValueError("Workflow snapshot agent IDs must be unique.")
        if any(not item.strip() or len(item) > 36 for item in self.agent_ids):
            raise ValueError("Workflow snapshot agent IDs must be valid agent IDs.")
        allowed = set(self.agent_ids)
        seen: set[tuple[str, str]] = set()
        for edge in self.connections:
            if edge.source_id not in allowed or edge.target_id not in allowed:
                raise ValueError("Workflow snapshot edges must reference snapshot agents only.")
            if edge.source_id == edge.target_id:
                raise ValueError("Workflow snapshot cannot contain self-edges.")
            pair = (edge.source_id, edge.target_id)
            if pair in seen:
                raise ValueError("Workflow snapshot cannot contain duplicate edges.")
            seen.add(pair)
        _require_acyclic_workflow_connections(self.agent_ids, self.connections)
        expected = self._digest_payload(
            version=self.version,
            run_id=self.run_id,
            agent_ids=self.agent_ids,
            connections=self.connections,
            operating_mode=self.operating_mode,
            allow_auto_spawn=self.allow_auto_spawn,
            created_at=self.created_at,
        )
        if self.digest != expected:
            raise ValueError("Workflow execution snapshot integrity check failed.")
        return self

    def assert_compatible_request(
        self,
        request: RunCreate,
        *,
        expected_run_id: str | None = None,
    ) -> None:
        if expected_run_id is not None and self.run_id != expected_run_id:
            raise ValueError("Workflow execution snapshot belongs to a different run.")
        if (
            self.operating_mode != request.operating_mode
            or self.allow_auto_spawn != request.allow_auto_spawn
        ):
            raise ValueError("Workflow mode or delegation policy changed after the run was queued.")
        request_edges = (
            list(request.connections)
            if request.connections is not None
            else [
                WorkflowConnection(
                    source_id=request.agent_ids[index],
                    target_id=request.agent_ids[index + 1],
                )
                for index in range(len(request.agent_ids) - 1)
            ]
        )
        if not set(self.agent_ids).issubset(set(request.agent_ids)):
            raise ValueError("The queued workflow removed an agent from its immutable base graph.")
        edge_key = lambda item: (
            item.source_id, item.source_port, item.target_id, item.target_port
        )
        current_edges = {edge_key(item) for item in request_edges}
        if any(edge_key(item) not in current_edges for item in self.connections):
            raise ValueError("The queued workflow changed an edge in its immutable base graph.")


class RunDecision(BaseModel):
    approved: bool
    feedback: str | None = Field(default=None, max_length=4000)

    @model_validator(mode="after")
    def revision_requires_feedback(self):
        if not self.approved and not str(self.feedback or "").strip():
            raise ValueError("Provide actionable feedback when requesting a revision.")
        return self


class AgentAutonomyScheduleCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    workflow_request: RunCreate
    interval_seconds: int = Field(default=3600, ge=900, le=31536000)
    max_runs: int = Field(default=24, ge=1, le=1000)
    max_consecutive_failures: int = Field(default=3, ge=1, le=10)
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def name_is_not_blank(cls, value: str) -> str:
        return _clean_text(value, "Schedule name", 2)


class AgentAutonomyScheduleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    workflow_request: RunCreate | None = None
    interval_seconds: int | None = Field(default=None, ge=900, le=31536000)
    max_runs: int | None = Field(default=None, ge=1, le=1000)
    max_consecutive_failures: int | None = Field(default=None, ge=1, le=10)
    enabled: bool | None = None

    @field_validator("name")
    @classmethod
    def name_is_not_blank(cls, value: str | None) -> str | None:
        return _clean_text(value, "Schedule name", 2) if value is not None else None


class AgentAutonomyScheduleOut(BaseModel):
    id: str
    session_id: str | None = None
    name: str
    workflow_request: RunCreate
    interval_seconds: int
    max_runs: int
    runs_started: int
    max_consecutive_failures: int
    consecutive_failures: int
    enabled: bool
    next_run_at: datetime
    last_run_at: datetime | None
    last_run_id: str | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime


class AgentExecutionOut(BaseModel):
    id: str
    agent_id: str | None
    agent_name: str
    model: str
    phase: str
    status: str
    input_summary: str
    execution_plan: dict | None = None
    output: str | None
    error: str | None
    duration_ms: int
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class AgentRunHistoryDeleteOut(BaseModel):
    agent_id: str
    deleted_executions: int
    deleted_tool_actions: int
    deleted_runs: int
    preserved_shared_runs: int
    preserved_active_runs: int = 0
    preserved_pending_tool_actions: int = 0
    preserved_uncertain_tool_actions: int = 0


class AgentRunHistoryDeleteAllOut(BaseModel):
    agents_included: int
    deleted_executions: int
    deleted_tool_actions: int
    deleted_runs: int
    preserved_active_runs: int
    preserved_pending_tool_actions: int
    preserved_uncertain_tool_actions: int = 0


class RunOut(BaseModel):
    id: str
    session_id: str | None = None
    prompt: str
    strategy: str
    status: str
    result: str | None
    created_at: datetime
    completed_at: datetime | None
    execution_attempts: int = 0
    steps: list[AgentExecutionOut] = Field(default_factory=list)
    model_config = ConfigDict(from_attributes=True)


class WorkflowSessionCreate(BaseModel):
    id: str | None = Field(default=None, min_length=1, max_length=128)
    name: str = Field(default="New session", min_length=1, max_length=180)

    @field_validator("id")
    @classmethod
    def session_id_is_safe(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = _clean_text(value, "Session ID")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", normalized):
            raise ValueError("Session ID may contain only letters, numbers, periods, underscores, colons, and hyphens.")
        return normalized

    @field_validator("name")
    @classmethod
    def session_name_is_clean(cls, value: str) -> str:
        return _clean_text(" ".join(value.split()), "Session name")


class WorkflowSessionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    archived: bool | None = None

    @field_validator("name")
    @classmethod
    def session_name_is_clean(cls, value: str | None) -> str | None:
        return _clean_text(" ".join(value.split()), "Session name") if value is not None else None


class WorkflowSessionOut(BaseModel):
    id: str
    name: str
    archived: bool
    agent_ids: list[str] = Field(default_factory=list)
    run_count: int
    last_run_id: str | None = None
    last_run_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)



class MCPRegistryFieldRequirementOut(BaseModel):
    name: str
    description: str = ""
    required: bool = False
    secret: bool = False
    has_default: bool = False


class MCPRegistryServerOut(BaseModel):
    name: str
    title: str
    description: str = ""
    version: str = ""
    repository_url: str = ""
    website_url: str = ""
    headers: list[MCPRegistryFieldRequirementOut] = Field(default_factory=list)
    variables: list[MCPRegistryFieldRequirementOut] = Field(default_factory=list)


class MCPRegistryConnectionValues(BaseModel):
    headers: dict[str, str] = Field(default_factory=dict)
    variables: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_configuration_values(self):
        if len(self.headers) > 20 or len(self.variables) > 20:
            raise ValueError("An MCP connection can contain at most 20 configured headers and 20 endpoint variables.")
        normalized_headers: set[str] = set()
        for name, value in self.headers.items():
            cleaned_name = name.strip()
            if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", cleaned_name):
                raise ValueError("MCP header names must contain only letters, digits, or hyphens.")
            if cleaned_name.lower() in normalized_headers:
                raise ValueError("MCP header names must be unique, ignoring case.")
            normalized_headers.add(cleaned_name.lower())
            if not isinstance(value, str) or not value.strip() or len(value) > 4096:
                raise ValueError(f"MCP header '{cleaned_name}' must contain 1 to 4096 characters.")
        for name, value in self.variables.items():
            cleaned_name = name.strip()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,79}", cleaned_name):
                raise ValueError("MCP endpoint variable names must be valid identifiers.")
            if not isinstance(value, str) or not value.strip() or len(value) > 1000:
                raise ValueError(f"MCP endpoint variable '{cleaned_name}' must contain 1 to 1000 characters.")
        return self


class MCPRegistryConnect(MCPRegistryConnectionValues):
    registry_name: str = Field(min_length=3, max_length=200)

    @field_validator("registry_name")
    @classmethod
    def registry_name_is_valid(cls, value: str) -> str:
        cleaned = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9._/-]{3,200}", cleaned):
            raise ValueError("Invalid MCP Registry server name.")
        return cleaned


class IntegrationCredentialUpdate(BaseModel):
    auth_type: Literal["bearer", "api_key"]
    credential: str = Field(min_length=1, max_length=4096)
    credential_header: str = Field(default="Authorization", min_length=1, max_length=120)
    credential_prefix: str = Field(default="Bearer ", max_length=80)

    @field_validator("credential")
    @classmethod
    def credential_not_blank(cls, value: str) -> str:
        return _clean_text(value, "Credential", 1)


class IntegrationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    base_url: str = Field(min_length=8, max_length=1000)
    openapi_spec: dict[str, Any] | None = None
    openapi_url: str | None = Field(default=None, max_length=2000)
    auth_type: Literal["none", "bearer", "api_key"] = "none"
    credential: str | None = Field(default=None, max_length=4096)
    credential_header: str = Field(default="Authorization", min_length=1, max_length=120)
    credential_prefix: str = Field(default="Bearer ", max_length=80)
    allow_private_network: bool = False
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def integration_name_not_blank(cls, value: str) -> str:
        return _clean_text(value, "Integration name", 2)

    @field_validator("base_url")
    @classmethod
    def validate_integration_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        try:
            parsed = urlsplit(cleaned)
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Integration base URL must be a valid HTTP or HTTPS URL.") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Integration base URL must be an absolute HTTP or HTTPS URL.")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("Integration base URL cannot contain credentials, query strings, or fragments.")
        return cleaned

    @field_validator("openapi_url")
    @classmethod
    def validate_openapi_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        try:
            parsed = urlsplit(cleaned)
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("OpenAPI URL must be a valid HTTP or HTTPS URL.") from exc
        if parsed.scheme not in {"https", "http"} or not parsed.hostname:
            raise ValueError("OpenAPI URL must be an absolute HTTP or HTTPS URL.")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("OpenAPI URL cannot contain credentials, query strings, or fragments.")
        return cleaned

    @field_validator("credential")
    @classmethod
    def credential_not_blank(cls, value: str | None) -> str | None:
        return _validate_api_key(value)

    @field_validator("credential_header")
    @classmethod
    def credential_header_safe(cls, value: str) -> str:
        cleaned = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9-]{1,100}", cleaned):
            raise ValueError("Credential header must contain only letters, numbers, and hyphens.")
        return cleaned

    @model_validator(mode="after")
    def validate_auth_and_openapi(self):
        if self.auth_type != "none" and not self.credential:
            raise ValueError("A credential is required for the selected authentication type.")
        if not self.allow_private_network and urlsplit(self.base_url).scheme != "https":
            raise ValueError("External integrations must use HTTPS. Enable private-network access only for a trusted internal service.")
        if self.openapi_spec is None and self.openapi_url is None:
            raise ValueError("Provide either an OpenAPI JSON document or an OpenAPI document URL.")
        if self.openapi_spec is not None and self.openapi_url is not None:
            raise ValueError("Provide the OpenAPI JSON document or its URL, not both.")
        if self.openapi_spec is not None and len(str(self.openapi_spec)) > 2_000_000:
            raise ValueError("OpenAPI document must be no larger than 2 MB.")
        if self.openapi_url and not self.allow_private_network and urlsplit(self.openapi_url).scheme != "https":
            raise ValueError("External OpenAPI document URLs must use HTTPS.")
        return self

class IntegrationOut(BaseModel):
    id: str
    name: str
    base_url: str
    connector_type: str = "openapi"
    remote_url: str | None = None
    registry_name: str | None = None
    registry_version: str | None = None
    registry_headers: list[MCPRegistryFieldRequirementOut] = Field(default_factory=list)
    registry_variables: list[MCPRegistryFieldRequirementOut] = Field(default_factory=list)
    connection_status: str = "connected"
    auth_type: str
    credential_header: str = "Authorization"
    credential_prefix: str = "Bearer "
    allow_private_network: bool
    enabled: bool
    has_credential: bool
    operation_ids: list[str]
    write_operation_ids: list[str] = Field(default_factory=list)
    operations: list[dict[str, str]] = Field(default_factory=list)
    read_operations: list[dict[str, str]] = Field(default_factory=list)
    accesses: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    last_connected_at: datetime | None = None
    last_health_check_at: datetime | None = None
    last_health_error: str | None = None


class ToolCatalogAgentGrantOut(BaseModel):
    agent_id: str
    agent_name: str
    operation_granted: bool
    write_authorized: bool
    requires_owner_approval: bool


class ToolCatalogEntryOut(BaseModel):
    integration_id: str
    integration_name: str
    connector_type: str
    registry_name: str | None = None
    enabled: bool
    connection_status: str
    operation_id: str
    method: str
    path: str
    summary: str
    permission: str
    agent_grants: list[ToolCatalogAgentGrantOut] = Field(default_factory=list)


class AgentIntegrationAccessUpsert(BaseModel):
    allowed_operations: list[str] = Field(default_factory=list, max_length=200)
    allowed_write_operations: list[str] = Field(default_factory=list, max_length=200)
    allow_write: bool = False
    @field_validator("allowed_write_operations")
    @classmethod
    def write_operation_ids_unique_and_safe(cls, value: list[str]) -> list[str]:
        cleaned = [_clean_text(item, "Write operation ID", 1) for item in value]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Write operation IDs must be unique.")
        if any(len(item) > 150 for item in cleaned):
            raise ValueError("Write operation IDs cannot exceed 150 characters.")
        return cleaned

    @field_validator("allowed_operations")
    @classmethod
    def operation_ids_unique_and_safe(cls, value: list[str]) -> list[str]:
        cleaned = [_clean_text(item, "Operation ID", 1) for item in value]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Operation IDs must be unique.")
        if any(len(item) > 150 for item in cleaned):
            raise ValueError("Operation IDs cannot exceed 150 characters.")
        return cleaned


class AgentIntegrationAccessOut(BaseModel):
    id: str
    agent_id: str
    integration_id: str
    allowed_operations: list[str]
    allowed_write_operations: list[str] = Field(default_factory=list)
    allow_write: bool
    model_config = ConfigDict(from_attributes=True)


class ToolActionOut(BaseModel):
    id: str
    run_id: str | None
    agent_id: str | None
    agent_name: str
    integration_id: str
    integration_name: str
    tool_name: str
    operation_id: str
    http_method: str
    path: str
    arguments: dict[str, Any]
    status: str
    result: str | None
    error: str | None
    approval_note: str | None
    created_at: datetime
    completed_at: datetime | None
    model_config = ConfigDict(from_attributes=True)


class ToolActionDecision(BaseModel):
    approved: bool
    note: str = Field(default="", max_length=1000)
    persist_operation_permission: bool = False
    grant_all_write_operations: bool = False


class ToolActionResolution(BaseModel):
    resolution: Literal["executed", "not_dispatched"]
    note: str = Field(min_length=12, max_length=1000)

    @field_validator("note")
    @classmethod
    def resolution_note_not_blank(cls, value: str) -> str:
        return _clean_text(value, "Resolution note", 12)


class ServiceNotificationOut(BaseModel):
    id: str
    service: str
    run_id: str | None
    title: str
    message: str
    status: str
    login_path: str
    created_at: datetime
    resolved_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


class WorkspaceProductFileMetadataOut(BaseModel):
    created_at: datetime
    updated_at: datetime


class WorkspaceProductSummaryOut(BaseModel):
    id: str
    name: str
    description: str
    file_count: int
    file_paths: list[str]
    file_metadata: dict[str, WorkspaceProductFileMetadataOut]
    created_by_agent_id: str | None
    created_by_agent_name: str
    run_id: str | None
    git_remote_repository: str | None = None
    git_remote_branch: str | None = None
    git_remote_sha: str | None = None
    git_auto_push_enabled: bool = False
    git_auto_draft_pr_enabled: bool = False
    created_at: datetime
    updated_at: datetime


class WorkspaceProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2_000)
    agent_id: str = Field(min_length=1, max_length=36)
    files: dict[str, str] = Field(min_length=1)

    @field_validator("agent_id")
    @classmethod
    def trim_agent_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Choose an agent repository to receive these files.")
        return cleaned


class WorkspaceProductGitAutomationUpdate(BaseModel):
    git_auto_push_enabled: bool = False
    git_auto_draft_pr_enabled: bool = False

    @model_validator(mode="after")
    def draft_pr_requires_auto_push(self):
        if self.git_auto_draft_pr_enabled and not self.git_auto_push_enabled:
            raise ValueError("Automatic draft pull requests require automatic branch publishing.")
        return self


class WorkspaceProductFileRename(BaseModel):
    old_path: str = Field(min_length=1, max_length=240)
    new_path: str = Field(min_length=1, max_length=240)

    @field_validator("old_path", "new_path")
    @classmethod
    def trim_file_path(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("File paths cannot be blank.")
        return cleaned


class WorkspaceProductDetailOut(WorkspaceProductSummaryOut):
    files: dict[str, str]


class WorkspaceProductValidationEvidenceIn(BaseModel):
    event_type: Literal[
        "problem_interview",
        "prototype_demo",
        "pricing_feedback",
        "pilot_interest",
        "pilot_proposal",
        "delivery_feedback",
    ]
    outcome: Literal["positive", "neutral", "negative", "inconclusive"]
    buyer_segment: str = Field(min_length=2, max_length=200)
    buyer_count: int = Field(ge=1, le=1000)
    evidence_note: str = Field(min_length=20, max_length=2000)
    evidence_url: str | None = Field(default=None, max_length=2000)
    occurred_at: datetime | None = None
    owner_confirmed: bool

    @field_validator("buyer_segment")
    @classmethod
    def clean_validation_buyer_segment(cls, value: str) -> str:
        return _clean_text(value, "Buyer segment", 2)

    @field_validator("evidence_note")
    @classmethod
    def clean_validation_evidence_note(cls, value: str) -> str:
        return _clean_text(value, "Validation evidence note", 20)

    @field_validator("evidence_url")
    @classmethod
    def validate_public_validation_evidence_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        try:
            parsed = urlsplit(cleaned)
            hostname = (parsed.hostname or "").rstrip(".").casefold()
            port = parsed.port
        except ValueError as exc:
            raise ValueError("Evidence URL must be a valid public HTTPS URL.") from exc
        if (
            parsed.scheme != "https"
            or not hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "Evidence URL must use public HTTPS without credentials, query parameters or fragments."
            )
        if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
            raise ValueError("Private or local evidence URLs are not accepted.")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private or address.is_loopback or address.is_link_local
            or address.is_multicast or address.is_reserved or address.is_unspecified
        ):
            raise ValueError("Private or non-public evidence IP addresses are not accepted.")
        if port is not None and not 1 <= port <= 65535:
            raise ValueError("Evidence URL contains an invalid port.")
        return cleaned

    @field_validator("occurred_at")
    @classmethod
    def normalize_validation_occurred_at(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Evidence occurrence time must include a timezone.")
        return value.astimezone(timezone.utc)


class WorkspaceProductValidationEvidenceOut(BaseModel):
    id: str
    product_id: str
    event_type: str
    outcome: str
    buyer_segment: str
    buyer_count: int
    evidence_note: str
    evidence_url: str | None
    occurred_at: datetime
    recorded_at: datetime
    owner_confirmed: bool
    event_source: str

    model_config = ConfigDict(from_attributes=True)


class WorkspaceProductChannelPerformanceSnapshotIn(BaseModel):
    plan_id: str = Field(min_length=16, max_length=16, pattern=r"^[0-9a-f]{16}$")
    measurement_reference: str = Field(min_length=2, max_length=120)
    channel_id: Literal[
        "search_content", "communities", "marketplaces", "partnerships", "referrals",
        "direct_sales", "paid_acquisition", "integrations", "launch_platforms",
    ]
    observed_at: datetime
    impressions: int | None = Field(default=None, ge=0, le=1_000_000_000)
    visits: int | None = Field(default=None, ge=0, le=1_000_000_000)
    qualified_leads: int | None = Field(default=None, ge=0, le=1_000_000_000)
    trials: int | None = Field(default=None, ge=0, le=1_000_000_000)
    reported_sales: int | None = Field(default=None, ge=0, le=1_000_000_000)
    spend_amount: Decimal | None = Field(default=None, ge=Decimal("0"), max_digits=24, decimal_places=6)
    spend_currency: str | None = Field(default=None, min_length=3, max_length=3)
    evidence_note: str = Field(min_length=20, max_length=2000)
    evidence_url: str | None = Field(default=None, max_length=2000)
    owner_confirmed: bool

    @model_validator(mode="after")
    def require_at_least_one_reported_metric(self):
        metrics = (
            self.impressions, self.visits, self.qualified_leads,
            self.trials, self.reported_sales, self.spend_amount,
        )
        if all(value is None for value in metrics):
            raise ValueError("Provide at least one measured funnel metric or spend observation.")
        return self

    @field_validator("measurement_reference", "evidence_note")
    @classmethod
    def clean_channel_measurement_text(cls, value: str, info) -> str:
        minimum = 2 if info.field_name == "measurement_reference" else 20
        cleaned = _clean_text(value, info.field_name.replace("_", " ").title(), minimum)
        if any(ord(char) < 32 for char in cleaned):
            raise ValueError(f"{info.field_name.replace('_', ' ').title()} cannot contain control characters.")
        if info.field_name == "evidence_note" and (
            re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", cleaned)
            or re.search(r"(?:\+?\d[\d .()/-]{6,}\d)", cleaned)
        ):
            raise ValueError("Use anonymised evidence notes; do not store buyer contact details.")
        return cleaned

    @field_validator("observed_at")
    @classmethod
    def channel_measurement_has_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Channel measurement time must include a timezone.")
        return value.astimezone(timezone.utc)

    @field_validator("spend_currency")
    @classmethod
    def normalize_channel_spend_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Spend currency must be a three-letter currency code.")
        return cleaned

    @field_validator("evidence_url")
    @classmethod
    def validate_channel_evidence_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        try:
            parsed = urlsplit(cleaned)
            hostname = (parsed.hostname or "").rstrip(".").casefold()
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Evidence URL must be a safe public HTTPS URL.") from exc
        if (
            parsed.scheme != "https" or not hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or hostname == "localhost"
            or hostname.endswith((".localhost", ".local", ".internal"))
        ):
            raise ValueError("Evidence URL must use public HTTPS without credentials, query strings or fragments.")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private or address.is_loopback or address.is_link_local
            or address.is_multicast or address.is_reserved or address.is_unspecified
        ):
            raise ValueError("Private or non-public evidence IP addresses are not accepted.")
        return cleaned

    @model_validator(mode="after")
    def channel_spend_requires_currency_pair(self):
        if (self.spend_amount is None) != (self.spend_currency is None):
            raise ValueError("Provide both spend_amount and spend_currency, or leave both unknown.")
        return self


class WorkspaceProductChannelPerformanceSnapshotOut(BaseModel):
    id: str
    product_id: str
    plan_id: str
    measurement_reference: str
    channel_id: str
    observed_at: datetime
    impressions: int
    visits: int
    qualified_leads: int
    trials: int
    reported_sales: int
    spend_amount: Decimal | None
    spend_currency: str | None
    evidence_note: str
    evidence_url: str | None
    owner_confirmed: bool
    event_source: str
    recorded_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WorkspaceProductProspectStageEventIn(BaseModel):
    plan_id: str = Field(min_length=16, max_length=16, pattern=r"^[0-9a-f]{16}$")
    prospect_reference: str = Field(min_length=11, max_length=80)
    event_reference: str = Field(min_length=2, max_length=120)
    channel_id: Literal[
        "search_content", "communities", "marketplaces", "partnerships", "referrals",
        "direct_sales", "paid_acquisition", "integrations", "launch_platforms",
    ]
    stage: Literal[
        "identified", "qualified", "demo_completed", "proposal_prepared", "proposal_sent", "lost",
    ]
    buyer_segment: str = Field(min_length=2, max_length=200)
    observed_at: datetime
    evidence_note: str = Field(min_length=20, max_length=2000)
    evidence_url: str | None = Field(default=None, max_length=2000)
    owner_confirmed: bool

    @field_validator("prospect_reference")
    @classmethod
    def clean_opaque_prospect_reference(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not re.fullmatch(r"(?:prospect|lead)-[a-z0-9][a-z0-9_-]{1,60}", cleaned):
            raise ValueError("Use an opaque reference such as prospect-001; do not store names or contact details.")
        return cleaned

    @field_validator("event_reference", "buyer_segment", "evidence_note")
    @classmethod
    def clean_prospect_event_text(cls, value: str, info) -> str:
        minimums = {"event_reference": 2, "buyer_segment": 2, "evidence_note": 20}
        cleaned = _clean_text(value, info.field_name.replace("_", " ").title(), minimums[info.field_name])
        if any(ord(char) < 32 for char in cleaned):
            raise ValueError("Prospect-stage text cannot contain control characters.")
        if info.field_name in {"buyer_segment", "evidence_note"} and (
            re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", cleaned)
            or re.search(r"(?:\+?\d[\d .()/-]{6,}\d)", cleaned)
        ):
            raise ValueError("Use anonymised prospect evidence; do not store names, email addresses or phone numbers.")
        return cleaned

    @field_validator("observed_at")
    @classmethod
    def prospect_event_requires_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Prospect-stage observation time must include a timezone.")
        return value.astimezone(timezone.utc)

    @field_validator("evidence_url")
    @classmethod
    def validate_prospect_evidence_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        try:
            parsed = urlsplit(cleaned)
            hostname = (parsed.hostname or "").rstrip(".").casefold()
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Prospect evidence URL must be a safe public HTTPS URL.") from exc
        if (
            parsed.scheme != "https" or not hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or hostname == "localhost"
            or hostname.endswith((".localhost", ".local", ".internal"))
        ):
            raise ValueError("Prospect evidence URL must be HTTPS without credentials, query strings or fragments.")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private or address.is_loopback or address.is_link_local
            or address.is_multicast or address.is_reserved or address.is_unspecified
        ):
            raise ValueError("Private or non-public prospect evidence URLs are not accepted.")
        return cleaned


class WorkspaceProductProspectStageEventOut(BaseModel):
    id: str
    product_id: str
    plan_id: str
    prospect_reference: str
    event_reference: str
    channel_id: str
    stage: str
    buyer_segment: str
    observed_at: datetime
    evidence_note: str
    evidence_url: str | None
    owner_confirmed: bool
    event_source: str
    commercial_pilot_id: str | None
    recorded_at: datetime

    model_config = ConfigDict(from_attributes=True)


class WorkspaceProductCommercialPilotIn(BaseModel):
    agreement_reference: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=3, max_length=240)
    buyer_segment: str = Field(min_length=2, max_length=200)
    scope_of_work: str = Field(min_length=20, max_length=5000)
    amount: Decimal = Field(gt=0, le=Decimal("1000000000000000"), max_digits=24, decimal_places=6)
    currency: str = Field(min_length=3, max_length=3)
    payment_terms: str = Field(min_length=5, max_length=1000)
    milestones: list[str] = Field(min_length=1, max_length=12)
    accepted_at: datetime
    evidence_note: str = Field(min_length=20, max_length=2000)
    evidence_url: str | None = Field(default=None, max_length=2000)
    owner_confirmed: bool
    prospect_reference: str | None = Field(default=None, min_length=11, max_length=80)
    source_plan_id: str | None = Field(default=None, min_length=16, max_length=16, pattern=r"^[0-9a-f]{16}$")
    source_channel_id: Literal[
        "search_content", "communities", "marketplaces", "partnerships", "referrals",
        "direct_sales", "paid_acquisition", "integrations", "launch_platforms",
    ] | None = None

    @field_validator("prospect_reference")
    @classmethod
    def clean_commercial_pilot_prospect_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not re.fullmatch(r"(?:prospect|lead)-[a-z0-9][a-z0-9_-]{1,60}", cleaned):
            raise ValueError("Use an opaque prospect reference such as prospect-001.")
        return cleaned

    @model_validator(mode="after")
    def prospect_link_requires_plan_and_channel(self):
        supplied = (self.prospect_reference is not None, self.source_plan_id is not None, self.source_channel_id is not None)
        if any(supplied) and not all(supplied):
            raise ValueError("A prospect-linked paid pilot requires prospect_reference, source_plan_id and source_channel_id together.")
        return self

    @field_validator("agreement_reference")
    @classmethod
    def clean_commercial_pilot_reference(cls, value: str) -> str:
        return _clean_text(value, "Agreement reference", 2)

    @field_validator("title", "buyer_segment", "scope_of_work", "payment_terms", "evidence_note")
    @classmethod
    def clean_commercial_pilot_text(cls, value: str, info) -> str:
        minimums = {
            "title": 3, "buyer_segment": 2, "scope_of_work": 20,
            "payment_terms": 5, "evidence_note": 20,
        }
        cleaned = _clean_text(value, info.field_name.replace("_", " ").title(), minimums[info.field_name])
        if info.field_name == "buyer_segment" and (
            re.search(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", cleaned)
            or re.search(r"(?:\+?\d[\d .()/-]{6,}\d)", cleaned)
        ):
            raise ValueError("Use an anonymised buyer segment; do not store buyer contact details.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def normalize_commercial_pilot_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Commercial pilot currency must be a three-letter code.")
        return cleaned

    @field_validator("milestones")
    @classmethod
    def clean_commercial_pilot_milestones(cls, value: list[str]) -> list[str]:
        cleaned = [" ".join(item.split()) for item in value if isinstance(item, str) and item.strip()]
        if not cleaned or len(cleaned) > 12 or any(len(item) > 240 for item in cleaned):
            raise ValueError("Provide 1 to 12 non-empty milestones, each no longer than 240 characters.")
        return cleaned

    @field_validator("accepted_at")
    @classmethod
    def commercial_pilot_acceptance_has_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paid-pilot acceptance time must include a timezone.")
        return value.astimezone(timezone.utc)

    @field_validator("evidence_url")
    @classmethod
    def validate_commercial_pilot_evidence_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        try:
            parsed = urlsplit(cleaned)
            hostname = (parsed.hostname or "").rstrip(".").casefold()
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Agreement evidence URL must be a safe public HTTPS URL.") from exc
        if (
            parsed.scheme != "https" or not hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or hostname == "localhost"
            or hostname.endswith((".localhost", ".local", ".internal"))
        ):
            raise ValueError("Agreement evidence URL must be HTTPS without credentials, query strings or fragments.")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private or address.is_loopback or address.is_link_local
            or address.is_multicast or address.is_reserved or address.is_unspecified
        ):
            raise ValueError("Private or non-public agreement evidence URLs are not accepted.")
        return cleaned


class WorkspaceProductCommercialPilotOut(BaseModel):
    id: str
    product_id: str
    income_opportunity_id: str
    agreement_reference: str
    title: str
    buyer_segment: str
    scope_of_work: str
    amount: Decimal
    currency: str
    payment_terms: str
    milestones: list[str]
    accepted_at: datetime
    evidence_note: str
    evidence_url: str | None
    owner_confirmed: bool
    event_source: str
    recorded_at: datetime
    prospect_reference: str | None
    source_plan_id: str | None
    source_channel_id: str | None

    model_config = ConfigDict(from_attributes=True)


class WorkspaceProductFileDeleteItem(BaseModel):
    product_id: str = Field(min_length=1, max_length=36)
    path: str = Field(min_length=1, max_length=240)

    @field_validator("product_id", "path")
    @classmethod
    def trim_delete_target(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Product IDs and resource paths cannot be blank.")
        return cleaned


class WorkspaceProductBulkFileDelete(BaseModel):
    resources: list[WorkspaceProductFileDeleteItem] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def resources_must_be_unique(self):
        targets = [(resource.product_id, resource.path) for resource in self.resources]
        if len(targets) != len(set(targets)):
            raise ValueError("A resource can only be selected once per bulk-delete request.")
        return self


class WorkspaceProductBulkFileDeleteOut(BaseModel):
    deleted_count: int
    products: list[WorkspaceProductSummaryOut]


class WorkspaceRepositoryFileOut(BaseModel):
    path: str
    mime_type: str
    size_bytes: int
    source_type: str
    source_url: str | None
    uploader_name: str
    agent_id: str | None
    agent_name: str | None
    created_at: datetime
    updated_at: datetime


class WorkspaceRepositorySummaryOut(BaseModel):
    id: str
    name: str
    description: str
    scope: str
    agent_ids: list[str]
    file_count: int
    total_bytes: int
    files: list[WorkspaceRepositoryFileOut]
    created_at: datetime
    updated_at: datetime


class WorkspaceRepositoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2_000)
    agent_ids: list[str] = Field(min_length=2, max_length=11)
    files: dict[str, str] = Field(default_factory=dict)

    @field_validator("agent_ids")
    @classmethod
    def validate_member_ids(cls, values: list[str]) -> list[str]:
        cleaned = [str(value).strip() for value in values]
        if any(not value for value in cleaned):
            raise ValueError("Choose at least two agents for a shared group repository.")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("An agent can only be selected once.")
        return cleaned


class WorkspaceRepositoryFilesUpload(BaseModel):
    # Folder uploads preserve nested relative paths in this mapping.
    files: dict[str, str] = Field(default_factory=dict)
    # Optional metadata update for an agent-owned repository. None means
    # "leave the existing description unchanged"; an empty string clears it.
    description: str | None = Field(default=None, max_length=2_000)

    @field_validator("description")
    @classmethod
    def trim_repository_description(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None


class AgentPrivateRepositoryUploadOut(BaseModel):
    """Non-sensitive acknowledgement; never returns a private repository manifest."""

    agent_id: str
    files_uploaded: int
    description_updated: bool
    message: str


class WorkspaceGoogleDriveImport(BaseModel):
    file_id: str = Field(min_length=5, max_length=200)
    path: str = Field(min_length=1, max_length=240)

    @field_validator("file_id", "path")
    @classmethod
    def trim_google_drive_import_fields(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("A Drive file and destination path are required.")
        return cleaned


class WorkspaceRepositoryImport(BaseModel):
    integration_id: str = Field(min_length=1, max_length=36)
    operation_id: str = Field(min_length=1, max_length=150)
    path: str = Field(min_length=1, max_length=240)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("integration_id", "operation_id", "path")
    @classmethod
    def trim_import_fields(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Integration, operation and destination path are required.")
        return cleaned


class WorkspaceAssetSummaryOut(BaseModel):
    id: str
    name: str
    mime_type: str
    size_bytes: int
    run_id: str | None
    agent_id: str | None
    agent_name: str
    integration_name: str
    created_at: datetime
    has_binary: bool
    source_url: str | None



class EcosystemBudgetUpdate(BaseModel):
    total_limit: Decimal | None
    currency: str = "USD"

    @field_validator("total_limit")
    @classmethod
    def validate_budget_limit(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and (not value.is_finite() or value < 0):
            raise ValueError("The total budget must be a finite non-negative amount or null.")
        return value

    @field_validator("currency")
    @classmethod
    def validate_budget_currency(cls, value: str) -> str:
        return normalize_currency_code(value)


class AgentBudgetLineOut(BaseModel):
    agent_id: str
    agent_name: str
    allocated_amount: Decimal
    spent_amount: Decimal
    remaining_amount: Decimal | None
    currency: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0


class AgentUsageLineOut(BaseModel):
    agent_id: str
    agent_name: str
    input_tokens: int
    output_tokens: int
    total_tokens: int


class EcosystemUsageOut(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    agents: list[AgentUsageLineOut]


class EcosystemBudgetOut(BaseModel):
    currency: str
    total_limit: Decimal | None
    total_allocated: Decimal
    total_spent: Decimal
    available: Decimal | None
    unallocated: Decimal | None
    allocations: list[AgentBudgetLineOut]
    usage: EcosystemUsageOut
    updated_at: datetime


class BudgetTransactionOut(BaseModel):
    id: str
    agent_id: str
    run_id: str | None
    amount: Decimal
    currency: str
    category: str
    note: str
    idempotency_key: str | None
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class IncomeOpportunityAssessmentIn(BaseModel):
    payout_currency: str | None = Field(default=None, min_length=3, max_length=3)
    gross_payout: Decimal | None = Field(default=None, ge=0, le=1000000000000000)
    estimated_hours: Decimal | None = Field(default=None, gt=0, le=1000000000)
    direct_cost: Decimal | None = Field(default=None, ge=0, le=1000000000000000)
    platform_fees: Decimal | None = Field(default=None, ge=0, le=1000000000000000)
    success_probability: Decimal | None = Field(default=None, ge=0, le=1)
    payment_reliability: Decimal | None = Field(default=None, ge=0, le=1)
    execution_feasibility: Decimal | None = Field(default=None, ge=0, le=1)
    downside_risk: Decimal | None = Field(default=None, ge=0, le=1)
    lawful: bool | None = None
    platform_compliant: bool | None = None
    source_verified: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("payout_currency")
    @classmethod
    def normalize_assessment_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if not cleaned.isalpha():
            raise ValueError("Payout currency must contain three letters.")
        return cleaned

    @field_validator("evidence_note")
    @classmethod
    def clean_assessment_evidence(cls, value: str) -> str:
        return _clean_text(value, "Assessment evidence", 20)


class IncomeOpportunityQualificationIn(BaseModel):
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("evidence_note")
    @classmethod
    def clean_qualification_evidence(cls, value: str) -> str:
        return _clean_text(value, "Qualification evidence", 20)


class IncomeOpportunityPreparationIn(BaseModel):
    destination_url: str = Field(min_length=8, max_length=2000)
    recipient_name: str = Field(default="", max_length=160)
    subject: str = Field(min_length=3, max_length=240)
    proposed_compensation: str = Field(min_length=5, max_length=240)
    payment_terms: str = Field(min_length=20, max_length=1000)
    opening: str = Field(min_length=20, max_length=2000)
    proposal_body: str = Field(min_length=80, max_length=12000)
    delivery_plan: str = Field(min_length=20, max_length=5000)
    milestones: list[str] = Field(default_factory=list, max_length=12)
    risks_and_assumptions: str = Field(min_length=20, max_length=4000)

    @field_validator("destination_url")
    @classmethod
    def validate_public_destination(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            parsed = urlsplit(cleaned)
            hostname = (parsed.hostname or "").rstrip(".").casefold()
            _ = parsed.port
        except ValueError as exc:
            raise ValueError("Destination must be a valid public HTTP(S) URL.") from exc
        if (
            parsed.scheme not in {"http", "https"}
            or not hostname
            or parsed.username
            or parsed.password
        ):
            raise ValueError("Destination must be a public HTTP(S) URL without embedded credentials.")
        if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
            raise ValueError("Private or local destinations are not accepted.")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            address = None
        if address is not None and (
            address.is_private or address.is_loopback or address.is_link_local
            or address.is_multicast or address.is_reserved or address.is_unspecified
        ):
            raise ValueError("Private or non-public destination IP addresses are not accepted.")
        return cleaned

    @field_validator("recipient_name", "subject", "proposed_compensation", "payment_terms", "opening", "proposal_body", "delivery_plan", "risks_and_assumptions")
    @classmethod
    def trim_preparation_text(cls, value: str, info) -> str:
        cleaned = value.strip()
        minimums = {"subject": 3, "proposed_compensation": 5, "payment_terms": 20, "opening": 20, "proposal_body": 80, "delivery_plan": 20, "risks_and_assumptions": 20}
        if len(cleaned) < minimums.get(info.field_name, 0):
            raise ValueError(f"{info.field_name} must contain at least {minimums[info.field_name]} non-space characters.")
        return cleaned

    @field_validator("milestones")
    @classmethod
    def clean_milestones(cls, value: list[str]) -> list[str]:
        cleaned = [" ".join(item.split()) for item in value if isinstance(item, str) and item.strip()]
        if len(cleaned) > 12 or any(len(item) > 240 for item in cleaned):
            raise ValueError("Provide at most 12 milestones, each no longer than 240 characters.")
        return cleaned


class IncomeOpportunityPreparationApprovalIn(BaseModel):
    draft_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("draft_hash")
    @classmethod
    def normalize_draft_hash(cls, value: str) -> str:
        return value.lower()

    @field_validator("evidence_note")
    @classmethod
    def clean_preparation_approval_evidence(cls, value: str) -> str:
        return _clean_text(value, "Approval evidence", 20)


class IncomeOpportunitySubmissionStartIn(BaseModel):
    draft_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("draft_hash")
    @classmethod
    def normalize_submission_draft_hash(cls, value: str) -> str:
        return value.lower()

    @field_validator("evidence_note")
    @classmethod
    def clean_submission_start_evidence(cls, value: str) -> str:
        return _clean_text(value, "Submission handoff evidence", 20)


class IncomeOpportunitySubmissionResultIn(BaseModel):
    attempt_id: str = Field(min_length=36, max_length=36)
    outcome: Literal["submitted", "not_submitted", "outcome_unknown"]
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("attempt_id")
    @classmethod
    def validate_submission_attempt_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        try:
            from uuid import UUID
            UUID(cleaned)
        except (TypeError, ValueError) as exc:
            raise ValueError("Submission attempt ID must be a valid UUID.") from exc
        return cleaned

    @field_validator("evidence_note")
    @classmethod
    def clean_submission_result_evidence(cls, value: str) -> str:
        return _clean_text(value, "Submission outcome evidence", 20)


class IncomeOpportunityClientResponseIn(BaseModel):
    attempt_id: str = Field(min_length=36, max_length=36)
    response: Literal["accepted", "declined", "revision_requested", "no_response"]
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("attempt_id")
    @classmethod
    def validate_client_response_attempt_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        try:
            from uuid import UUID
            UUID(cleaned)
        except (TypeError, ValueError) as exc:
            raise ValueError("Submission attempt ID must be a valid UUID.") from exc
        return cleaned

    @field_validator("evidence_note")
    @classmethod
    def clean_client_response_evidence(cls, value: str) -> str:
        return _clean_text(value, "Client response evidence", 20)


class IncomeOpportunityDeliveryStartIn(BaseModel):
    attempt_id: str = Field(min_length=36, max_length=36)
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("attempt_id")
    @classmethod
    def validate_delivery_attempt_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        try:
            from uuid import UUID
            UUID(cleaned)
        except (TypeError, ValueError) as exc:
            raise ValueError("Submission attempt ID must be a valid UUID.") from exc
        return cleaned

    @field_validator("evidence_note")
    @classmethod
    def clean_delivery_start_evidence(cls, value: str) -> str:
        return _clean_text(value, "Delivery start evidence", 20)


class IncomeOpportunityMilestoneUpdateIn(BaseModel):
    delivery_id: str = Field(min_length=36, max_length=36)
    milestone_id: str = Field(pattern=r"^[a-fA-F0-9]{32}$")
    action: Literal["started", "completed", "blocked"]
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("delivery_id")
    @classmethod
    def validate_delivery_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        try:
            from uuid import UUID
            UUID(cleaned)
        except (TypeError, ValueError) as exc:
            raise ValueError("Delivery ID must be a valid UUID.") from exc
        return cleaned

    @field_validator("milestone_id")
    @classmethod
    def normalize_milestone_id(cls, value: str) -> str:
        return value.lower()

    @field_validator("evidence_note")
    @classmethod
    def clean_milestone_evidence(cls, value: str) -> str:
        return _clean_text(value, "Milestone evidence", 20)


class IncomeOpportunityDeliveryCompleteIn(BaseModel):
    delivery_id: str = Field(min_length=36, max_length=36)
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("delivery_id")
    @classmethod
    def validate_delivery_completion_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        try:
            from uuid import UUID
            UUID(cleaned)
        except (TypeError, ValueError) as exc:
            raise ValueError("Delivery ID must be a valid UUID.") from exc
        return cleaned

    @field_validator("evidence_note")
    @classmethod
    def clean_delivery_completion_evidence(cls, value: str) -> str:
        return _clean_text(value, "Delivery completion evidence", 20)


class IncomeOpportunityInvoicePrepareIn(BaseModel):
    invoice_number: str = Field(min_length=1, max_length=80)
    client_name: str = Field(min_length=2, max_length=240)
    billing_contact: str = Field(min_length=3, max_length=240)
    description: str = Field(min_length=20, max_length=2000)
    currency: str = Field(min_length=3, max_length=3)
    subtotal: Decimal = Field(gt=0, le=1000000000000000)
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0, le=1000000000000000)
    due_date: date
    payment_terms: str = Field(min_length=5, max_length=1000)

    @field_validator("invoice_number", "client_name", "billing_contact", "description", "payment_terms")
    @classmethod
    def clean_invoice_text(cls, value: str) -> str:
        return _clean_text(value, 2000)

    @field_validator("currency")
    @classmethod
    def normalize_invoice_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Invoice currency must be a three-letter currency code.")
        return cleaned

    @model_validator(mode="after")
    def validate_invoice_amount_precision(self):
        for value in (self.subtotal, self.tax_amount):
            if not value.is_finite() or value.as_tuple().exponent < -6:
                raise ValueError("Invoice amounts must be finite and use at most six decimal places.")
        total = self.subtotal + self.tax_amount
        if not total.is_finite() or total <= 0 or total > Decimal("1000000000000000"):
            raise ValueError("Invoice total is outside the supported range.")
        return self


class IncomeOpportunityInvoiceApprovalIn(BaseModel):
    invoice_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("invoice_hash")
    @classmethod
    def normalize_invoice_hash(cls, value: str) -> str:
        return value.lower()

    @field_validator("evidence_note")
    @classmethod
    def clean_invoice_approval_evidence(cls, value: str) -> str:
        return _clean_text(value, 2000)


class IncomeOpportunityInvoiceIssueIn(BaseModel):
    invoice_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    owner_confirmed: bool
    external_reference: str = Field(default="", max_length=200)
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("invoice_hash")
    @classmethod
    def normalize_issue_invoice_hash(cls, value: str) -> str:
        return value.lower()

    @field_validator("external_reference", "evidence_note")
    @classmethod
    def clean_issue_invoice_text(cls, value: str) -> str:
        return _clean_text(value, 2000)


class IncomeOpportunityInvoiceReconcileIn(BaseModel):
    invoice_hash: str = Field(pattern=r"^[a-fA-F0-9]{64}$")
    ledger_entry_id: str = Field(min_length=36, max_length=36)
    owner_confirmed: bool
    evidence_note: str = Field(min_length=20, max_length=2000)

    @field_validator("invoice_hash")
    @classmethod
    def normalize_reconcile_invoice_hash(cls, value: str) -> str:
        return value.lower()

    @field_validator("ledger_entry_id")
    @classmethod
    def validate_reconcile_ledger_entry_id(cls, value: str) -> str:
        cleaned = value.strip().lower()
        try:
            from uuid import UUID
            UUID(cleaned)
        except (TypeError, ValueError) as exc:
            raise ValueError("Ledger entry ID must be a valid UUID.") from exc
        return cleaned

    @field_validator("evidence_note")
    @classmethod
    def clean_reconciliation_evidence(cls, value: str) -> str:
        return _clean_text(value, 2000)


class IncomeOpportunityLeadOut(BaseModel):
    id: str
    name: str
    category: str
    source_name: str
    source_url: str
    evidence_id: str | None = None
    evidence_title: str
    evidence_excerpt: str
    published_at: str | None = None
    expires_at: str | None = None
    gross_payout: Decimal | None = None
    payout_currency: str | None = None
    estimated_hours: Decimal | None = None
    payment_terms: str | None = None
    payment_timing: str | None = None
    eligibility: str | None = None
    location: str | None = None
    required_capabilities: list[str] = Field(default_factory=list)
    economics_complete: bool
    status: str
    actual_income_verified: bool
    assessment: dict[str, Any] | None = None
    assessment_evidence: str | None = None
    assessed_at: datetime | None = None
    first_run_id: str | None = None
    last_run_id: str | None = None
    discovered_at: datetime
    last_seen_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class IncomeWebhookEventIn(BaseModel):
    """Normalized payout event accepted only after HMAC verification."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=1, max_length=200)
    transaction_id: str = Field(min_length=1, max_length=200)
    event_type: str = Field(min_length=1, max_length=40)
    amount: Decimal = Field(gt=Decimal("0"), max_digits=18, decimal_places=6)
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    occurred_at: datetime
    destination_status: Literal[
        "pending", "processing", "credited", "settled", "failed", "reversed"
    ]
    destination_reference: str | None = Field(default=None, max_length=200)

    @field_validator("event_id", "transaction_id", "event_type")
    @classmethod
    def identifiers_are_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Event identifiers and event type cannot be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def normalize_webhook_currency(cls, value: str) -> str:
        return value.upper()

    @field_validator("occurred_at")
    @classmethod
    def webhook_timestamp_has_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Payout event timestamp must include a timezone.")
        return value

    @field_validator("destination_reference")
    @classmethod
    def normalize_destination_reference(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def credited_payout_requires_destination_reference(self):
        if self.destination_status in {"credited", "settled"} and not self.destination_reference:
            raise ValueError("Credited payouts require a destination reference.")
        return self

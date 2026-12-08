import re
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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


class AgentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    role: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=500)
    model: str = Field(min_length=3, max_length=240)
    system_prompt: str = Field(min_length=8, max_length=12000)
    max_tokens: int = Field(default=1200, ge=128, le=4096)
    node_type: Literal["question", "specialist"] = "specialist"
    user_question: str | None = Field(default=None, max_length=20000)
    web_research_enabled: bool = True
    max_research_searches: int = Field(default=2, ge=1, le=4)
    research_instructions: str = Field(default="", max_length=2000)
    enabled: bool = True

    @field_validator("name", "role")
    @classmethod
    def required_labels_are_not_blank(cls, value: str, info) -> str:
        return _clean_text(value, info.field_name.replace("_", " ").title(), 2)

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        return value.strip()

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

    @model_validator(mode="after")
    def validate_workflow_node(self):
        question = (self.user_question or "").strip()
        if self.node_type == "question" and len(question) < 2:
            raise ValueError("A question node must contain the user question.")
        if self.node_type == "specialist" and question:
            raise ValueError("Only a question node can contain a user question.")
        if self.node_type == "specialist" and self.research_instructions:
            raise ValueError("Research instructions are only available on question nodes.")
        self.user_question = question or None
        return self


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    role: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, min_length=3, max_length=240)
    system_prompt: str | None = Field(default=None, min_length=8, max_length=12000)
    max_tokens: int | None = Field(default=None, ge=128, le=4096)
    node_type: Literal["question", "specialist"] | None = None
    user_question: str | None = Field(default=None, max_length=20000)
    web_research_enabled: bool | None = None
    max_research_searches: int | None = Field(default=None, ge=1, le=4)
    research_instructions: str | None = Field(default=None, max_length=2000)
    enabled: bool | None = None

    @field_validator("name", "role")
    @classmethod
    def required_labels_are_not_blank(cls, value: str | None, info) -> str | None:
        return _clean_text(value, info.field_name.replace("_", " ").title(), 2) if value is not None else None

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        return value.strip() if value is not None else None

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
    def validate_workflow_node_update(self):
        question = (self.user_question or "").strip()
        has_question_data = "user_question" in self.model_fields_set and bool(question)
        has_question_research = (
            "research_instructions" in self.model_fields_set
            and bool((self.research_instructions or "").strip())
        )
        node_type_is_explicit = "node_type" in self.model_fields_set

        if (has_question_data or has_question_research) and not node_type_is_explicit:
            raise ValueError(
                "Specify node_type='question' when updating question-only fields."
            )
        if node_type_is_explicit:
            if self.node_type == "question" and len(question) < 2:
                raise ValueError("A question node must contain the user question.")
            if self.node_type == "specialist" and question:
                raise ValueError("Only a question node can contain a user question.")
            if self.node_type == "specialist" and self.research_instructions:
                raise ValueError("Research instructions are only available on question nodes.")
        if "user_question" in self.model_fields_set:
            self.user_question = question or None
        return self

    @model_validator(mode="after")
    def reject_null_for_required_fields(self):
        for field_name in ("name", "role", "description", "model", "system_prompt", "max_tokens", "node_type", "web_research_enabled", "max_research_searches", "research_instructions", "enabled"):
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"{field_name} cannot be null.")
        return self


class AgentOut(BaseModel):
    id: str
    name: str
    role: str
    description: str
    model: str
    system_prompt: str
    max_tokens: int
    node_type: str
    user_question: str | None
    web_research_enabled: bool
    max_research_searches: int
    research_instructions: str
    enabled: bool
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class WorkflowConnection(BaseModel):
    source_id: str
    target_id: str

    @field_validator("source_id", "target_id")
    @classmethod
    def connection_ids_are_nonblank(cls, value: str) -> str:
        return _clean_text(value, "Connection agent ID")


class WorkflowDiagramPosition(BaseModel):
    x: float = Field(ge=0, le=100000, allow_inf_nan=False)
    y: float = Field(ge=0, le=100000, allow_inf_nan=False)


class WorkflowDiagramUpdate(BaseModel):
    node_ids: list[str] = Field(default_factory=list, max_length=12)
    positions: dict[str, WorkflowDiagramPosition] = Field(default_factory=dict)
    scales: dict[str, float] = Field(default_factory=dict)
    connections: list[WorkflowConnection] = Field(default_factory=list, max_length=66)

    @field_validator("node_ids")
    @classmethod
    def diagram_node_ids_are_unique_and_nonblank(cls, value: list[str]) -> list[str]:
        cleaned = [_clean_text(item, "Diagram agent ID") for item in value]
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
        return self


class WorkflowDiagramOut(BaseModel):
    node_ids: list[str]
    positions: dict[str, WorkflowDiagramPosition]
    scales: dict[str, float]
    connections: list[WorkflowConnection]
    updated_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)


class RunCreate(BaseModel):
    agent_ids: list[str] = Field(min_length=1, max_length=12)
    # None preserves compatibility with older clients that sent an ordered chain.
    # New diagram clients always send the explicit list, including an empty list.
    connections: list[WorkflowConnection] | None = Field(default=None, max_length=66)
    # Accepted for older clients; current workflow execution uses each Agent.max_tokens.
    max_tokens: int = Field(default=1200, ge=64, le=4096)

    @field_validator("agent_ids")
    @classmethod
    def agent_ids_are_unique_and_nonblank(cls, value: list[str]) -> list[str]:
        if any(not item.strip() for item in value):
            raise ValueError("Agent IDs cannot be blank.")
        if len(set(value)) != len(value):
            raise ValueError("An agent can only appear once in a workflow.")
        return value

    @model_validator(mode="after")
    def validate_workflow_connections(self):
        if self.connections is None:
            return self
        allowed = set(self.agent_ids)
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
        return self


class AgentExecutionOut(BaseModel):
    id: str
    agent_id: str | None
    agent_name: str
    model: str
    phase: str
    status: str
    input_summary: str
    output: str | None
    error: str | None
    duration_ms: int
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class RunOut(BaseModel):
    id: str
    prompt: str
    strategy: str
    status: str
    result: str | None
    created_at: datetime
    completed_at: datetime | None
    steps: list[AgentExecutionOut] = Field(default_factory=list)
    model_config = ConfigDict(from_attributes=True)

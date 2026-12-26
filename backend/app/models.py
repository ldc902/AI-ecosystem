from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint, false, true, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

class Base(DeclarativeBase):
    pass

class Provider(Base):
    __tablename__ = "providers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    provider_type: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    api_base: Mapped[str | None] = mapped_column(String(500), nullable=True)
    api_key_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

class WorkspaceOAuthAccount(Base):
    """One owner-authorized external account linked to this single workspace."""

    __tablename__ = "workspace_oauth_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    account_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    account_email: Mapped[str] = mapped_column(String(320), nullable=False)
    granted_scopes: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    credential_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Agent(Base):
    __tablename__ = "agents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    parent_agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    # Legacy storage only: migration clears all historical values; runtime never reads this column.
    role: Mapped[str] = mapped_column(String(120), default="", server_default="", nullable=False)
    config: Mapped[dict] = mapped_column(JSON, default=lambda: {"agent": ""}, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")
    query: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    model: Mapped[str] = mapped_column(String(240))
    system_prompt: Mapped[str] = mapped_column(Text)
    max_tokens: Mapped[int] = mapped_column(Integer, default=1200, server_default="1200", nullable=False)
    node_type: Mapped[str] = mapped_column(String(20), default="specialist", nullable=False)
    user_question: Mapped[str | None] = mapped_column(Text, nullable=True)
    web_research_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    max_research_searches: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    research_instructions: Mapped[str] = mapped_column(Text, default="", nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


Index(
    "uq_agents_name_normalized",
    func.lower(func.trim(Agent.__table__.c.name)),
    unique=True,
)


class RunRecord(Base):
    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_created_at", "created_at"),
        Index("ix_runs_status_lease_expiry", "status", "execution_lease_expires_at"),
        Index("ix_runs_session_created_at", "session_id", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=False)
    prompt: Mapped[str] = mapped_column(Text)
    strategy: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(30), default="queued")
    execution_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    workflow_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    workflow_handoffs: Mapped[dict[str, dict]] = mapped_column(
        JSON, default=dict, server_default="{}", nullable=False
    )
    execution_lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    execution_lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    steps: Mapped[list["AgentExecution"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="AgentExecution.created_at"
    )


class WorkflowSession(Base):
    """Durable, resumable workspace workflow conversation and memory boundary."""

    __tablename__ = "workflow_sessions"
    __table_args__ = (
        Index("ix_workflow_sessions_updated", "updated_at"),
        Index("ix_workflow_sessions_last_run_at", "last_run_at"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False, default="New session")
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    agent_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    run_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    last_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), nullable=True
    )
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

class AgentExecution(Base):
    __tablename__ = "agent_executions"
    __table_args__ = (Index("ix_agent_executions_run_id", "run_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    agent_name: Mapped[str] = mapped_column(String(120))
    model: Mapped[str] = mapped_column(String(240))
    phase: Mapped[str] = mapped_column(String(30), default="work")
    status: Mapped[str] = mapped_column(String(30))
    input_summary: Mapped[str] = mapped_column(Text)
    execution_plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    run: Mapped[RunRecord] = relationship(back_populates="steps")


class WorkflowDiagram(Base):
    """The shared workspace's saved multi-agent diagram."""

    __tablename__ = "workflow_diagrams"

    # This self-hosted workspace currently has one shared diagram.
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="workspace")
    node_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    positions: Mapped[dict[str, dict[str, float]]] = mapped_column(JSON, default=dict, nullable=False)
    scales: Mapped[dict[str, float]] = mapped_column(JSON, default=dict, nullable=False)
    connections: Mapped[list[dict[str, str]]] = mapped_column(JSON, default=list, nullable=False)
    auto_spawn_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true(), nullable=False)
    operating_mode: Mapped[str] = mapped_column(
        String(20), default="unsupervised", server_default="unsupervised", nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WorkspaceAgentConfiguration(Base):
    """Workspace-wide defaults shared by every agent."""

    __tablename__ = "workspace_agent_configurations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="workspace")
    common_context: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class IntegrationConnection(Base):
    """A discovered MCP or OpenAPI service shared by the workspace."""

    __tablename__ = "integration_connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(120))
    base_url: Mapped[str] = mapped_column(String(1000))
    connector_type: Mapped[str] = mapped_column(String(20), default="openapi", nullable=False)
    openapi_spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    remote_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    registry_name: Mapped[str | None] = mapped_column(String(240), nullable=True, index=True)
    registry_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    remote_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    mcp_tools: Mapped[list | None] = mapped_column(JSON, nullable=True)
    connection_status: Mapped[str] = mapped_column(String(30), default="connected", nullable=False)
    auth_type: Mapped[str] = mapped_column(String(20), default="none", nullable=False)
    credential_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    credential_header: Mapped[str] = mapped_column(String(120), default="Authorization", nullable=False)
    credential_prefix: Mapped[str] = mapped_column(String(80), default="Bearer ", nullable=False)
    allow_private_network: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_health_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_health_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AgentIntegrationAccess(Base):
    """Explicit per-agent allowlist and write policy for an integration."""

    __tablename__ = "agent_integration_access"
    __table_args__ = (
        UniqueConstraint("agent_id", "integration_id", name="uq_agent_integration_access"),
        Index("ix_agent_integration_access_agent_id", "agent_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    integration_id: Mapped[str] = mapped_column(ForeignKey("integration_connections.id", ondelete="CASCADE"), nullable=False)
    allowed_operations: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    allowed_write_operations: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    allow_write: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    permissions_initialized: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false(), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AgentToolAction(Base):
    """Auditable tool invocation, including writes awaiting human approval."""

    __tablename__ = "agent_tool_actions"
    __table_args__ = (
        Index("ix_agent_tool_actions_status_created", "status", "created_at"),
        Index("ix_agent_tool_actions_run_id", "run_id"),
        Index(
            "uq_agent_tool_actions_run_agent_invocation",
            "run_id",
            "agent_id",
            "invocation_fingerprint",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    agent_name: Mapped[str] = mapped_column(String(120))
    integration_id: Mapped[str] = mapped_column(String(36))
    integration_name: Mapped[str] = mapped_column(String(120))
    tool_name: Mapped[str] = mapped_column(String(160))
    operation_id: Mapped[str] = mapped_column(String(160))
    http_method: Mapped[str] = mapped_column(String(12))
    path: Mapped[str] = mapped_column(String(1000))
    arguments: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    invocation_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="started", nullable=False)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ServiceNotification(Base):
    """A durable prompt for the workspace owner to authenticate with an external service."""

    __tablename__ = "service_notifications"
    __table_args__ = (
        Index("ix_service_notifications_status_created", "status", "created_at"),
        Index("ix_service_notifications_service_status", "service", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    service: Mapped[str] = mapped_column(String(120), nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    login_path: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkspaceProduct(Base):
    """A durable source bundle created and revised by workspace agents."""

    __tablename__ = "workspace_products"
    __table_args__ = (
        Index("ix_workspace_products_updated_at", "updated_at"),
        Index("ix_workspace_products_run_id", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    files: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    file_metadata: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}", nullable=False)
    created_by_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by_agent_name: Mapped[str] = mapped_column(String(120), default="Agent", nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    git_remote_repository: Mapped[str | None] = mapped_column(String(201), nullable=True)
    git_remote_branch: Mapped[str | None] = mapped_column(String(180), nullable=True)
    git_remote_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    git_remote_base_files: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    git_auto_push_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    git_auto_draft_pr_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    @validates("files")
    def track_file_timestamps(self, _key: str, files: dict) -> dict:
        """Keep creation and modification dates for each saved resource path."""
        if not isinstance(files, dict):
            return files

        now = utcnow().isoformat()
        previous_files = self.__dict__.get("files")
        if not isinstance(previous_files, dict):
            previous_files = {}
        stored_metadata = self.__dict__.get("file_metadata")
        if not isinstance(stored_metadata, dict):
            stored_metadata = {}

        created_fallback = self.__dict__.get("created_at")
        updated_fallback = self.__dict__.get("updated_at")
        created_fallback_value = (
            created_fallback.isoformat() if isinstance(created_fallback, datetime) else now
        )
        updated_fallback_value = (
            updated_fallback.isoformat() if isinstance(updated_fallback, datetime) else now
        )

        next_metadata: dict[str, dict[str, str]] = {}
        for path, content in files.items():
            previous_entry = stored_metadata.get(path)
            if not isinstance(previous_entry, dict):
                previous_entry = {}

            created_at = previous_entry.get("created_at") or created_fallback_value
            updated_at = previous_entry.get("updated_at") or updated_fallback_value

            if path not in previous_files:
                created_at = now
                updated_at = now
            elif previous_files[path] != content:
                updated_at = now

            next_metadata[path] = {
                "created_at": created_at,
                "updated_at": updated_at,
            }

        # Assign a fresh JSON object so SQLAlchemy always persists the change.
        self.file_metadata = next_metadata
        return files



class WorkspaceProductValidationEvidence(Base):
    """Append-only, owner-attested buyer-validation observations for one private product."""

    __tablename__ = "workspace_product_validation_evidence"
    __table_args__ = (
        Index(
            "ix_product_validation_evidence_product_recorded",
            "product_id",
            "recorded_at",
        ),
        CheckConstraint("buyer_count >= 1", name="ck_product_validation_buyer_count_positive"),
        CheckConstraint(
            "event_type IN ('problem_interview', 'prototype_demo', 'pricing_feedback', "
            "'pilot_interest', 'pilot_proposal', 'delivery_feedback')",
            name="ck_product_validation_event_type",
        ),
        CheckConstraint(
            "outcome IN ('positive', 'neutral', 'negative', 'inconclusive')",
            name="ck_product_validation_outcome",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    product_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    buyer_segment: Mapped[str] = mapped_column(String(200), nullable=False)
    buyer_count: Mapped[int] = mapped_column(Integer, nullable=False)
    evidence_note: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )
    owner_confirmed: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=true(),
        nullable=False,
    )
    event_source: Mapped[str] = mapped_column(
        String(32),
        default="owner_attestation",
        server_default="owner_attestation",
        nullable=False,
    )


class WorkspaceProductCommercialPilot(Base):
    """Owner-attested accepted paid pilot linked to the standard delivery/invoice workflow."""

    __tablename__ = "workspace_product_commercial_pilots"
    __table_args__ = (
        UniqueConstraint("product_id", "agreement_reference", name="uq_product_commercial_pilot_reference"),
        UniqueConstraint("income_opportunity_id", name="uq_product_commercial_pilot_income_opportunity"),
        Index("ix_product_commercial_pilots_product_accepted", "product_id", "accepted_at"),
        Index(
            "uq_product_commercial_pilot_prospect_reference",
            "product_id",
            "prospect_reference",
            unique=True,
        ),
        CheckConstraint("amount > 0", name="ck_product_commercial_pilot_positive_amount"),
        CheckConstraint(
            "length(currency) = 3 AND currency = upper(currency)",
            name="ck_product_commercial_pilot_currency",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("workspace_products.id", ondelete="CASCADE"), nullable=False)
    income_opportunity_id: Mapped[str] = mapped_column(
        ForeignKey("income_opportunity_leads.id", ondelete="RESTRICT"), nullable=False
    )
    agreement_reference: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    buyer_segment: Mapped[str] = mapped_column(String(200), nullable=False)
    scope_of_work: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    payment_terms: Mapped[str] = mapped_column(String(1000), nullable=False)
    milestones: Mapped[list] = mapped_column(JSON, nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    evidence_note: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    owner_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    event_source: Mapped[str] = mapped_column(
        String(32), default="owner_attestation", server_default="owner_attestation", nullable=False
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False
    )
    prospect_reference: Mapped[str | None] = mapped_column(String(80), nullable=True)
    source_plan_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_channel_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class WorkspaceProductChannelPerformanceSnapshot(Base):
    """Append-only cumulative acquisition metrics attested by the workspace owner."""

    __tablename__ = "workspace_product_channel_performance"
    __table_args__ = (
        UniqueConstraint(
            "product_id",
            "measurement_reference",
            name="uq_product_channel_measurement_reference",
        ),
        Index(
            "ix_product_channel_performance_plan_channel_observed",
            "product_id",
            "plan_id",
            "channel_id",
            "observed_at",
        ),
        CheckConstraint("impressions IS NULL OR impressions >= 0", name="ck_product_channel_impressions_nonnegative"),
        CheckConstraint("visits IS NULL OR visits >= 0", name="ck_product_channel_visits_nonnegative"),
        CheckConstraint("qualified_leads IS NULL OR qualified_leads >= 0", name="ck_product_channel_qualified_nonnegative"),
        CheckConstraint("trials IS NULL OR trials >= 0", name="ck_product_channel_trials_nonnegative"),
        CheckConstraint("reported_sales IS NULL OR reported_sales >= 0", name="ck_product_channel_sales_nonnegative"),
        CheckConstraint("spend_amount IS NULL OR spend_amount >= 0", name="ck_product_channel_spend_nonnegative"),
        CheckConstraint(
            "(spend_amount IS NULL AND spend_currency IS NULL) OR "
            "(spend_amount IS NOT NULL AND spend_currency IS NOT NULL)",
            name="ck_product_channel_spend_currency_pair",
        ),
        CheckConstraint(
            "spend_currency IS NULL OR (length(spend_currency) = 3 AND spend_currency = upper(spend_currency))",
            name="ck_product_channel_currency",
        ),
        CheckConstraint(
            "channel_id IN ('search_content', 'communities', 'marketplaces', 'partnerships', "
            "'referrals', 'direct_sales', 'paid_acquisition', 'integrations', 'launch_platforms')",
            name="ck_product_channel_supported_channel",
        ),
        CheckConstraint("length(plan_id) = 16", name="ck_product_channel_plan_id_length"),
        CheckConstraint("owner_confirmed = true", name="ck_product_channel_owner_confirmed"),
        CheckConstraint("event_source = 'owner_attestation'", name="ck_product_channel_event_source"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    product_id: Mapped[str] = mapped_column(ForeignKey("workspace_products.id", ondelete="CASCADE"), nullable=False)
    plan_id: Mapped[str] = mapped_column(String(16), nullable=False)
    measurement_reference: Mapped[str] = mapped_column(String(120), nullable=False)
    channel_id: Mapped[str] = mapped_column(String(40), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    impressions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    visits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    qualified_leads: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trials: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reported_sales: Mapped[int | None] = mapped_column(Integer, nullable=True)
    spend_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 6), nullable=True)
    spend_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    evidence_note: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    owner_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    event_source: Mapped[str] = mapped_column(String(32), default="owner_attestation", server_default="owner_attestation", nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, server_default=func.now(), nullable=False)



class WorkspaceProductProspectStageEvent(Base):
    """Append-only anonymised funnel stage event linked to a private product and optional accepted pilot."""

    __tablename__ = "workspace_product_prospect_stage_events"
    __table_args__ = (
        UniqueConstraint(
            "product_id",
            "event_reference",
            name="uq_product_prospect_event_reference",
        ),
        UniqueConstraint(
            "commercial_pilot_id",
            name="uq_product_prospect_stage_pilot_link",
        ),
        Index(
            "ix_product_prospect_history",
            "product_id",
            "plan_id",
            "prospect_reference",
            "observed_at",
        ),
        Index(
            "ix_product_prospect_channel_stage",
            "product_id",
            "plan_id",
            "channel_id",
            "stage",
            "observed_at",
        ),
        CheckConstraint("length(plan_id) = 16", name="ck_product_prospect_plan_id_length"),
        CheckConstraint(
            "channel_id IN ('search_content', 'communities', 'marketplaces', 'partnerships', "
            "'referrals', 'direct_sales', 'paid_acquisition', 'integrations', 'launch_platforms')",
            name="ck_product_prospect_supported_channel",
        ),
        CheckConstraint(
            "stage IN ('identified', 'qualified', 'demo_completed', 'proposal_prepared', "
            "'proposal_sent', 'paid_pilot_accepted', 'lost')",
            name="ck_product_prospect_supported_stage",
        ),
        CheckConstraint("owner_confirmed = true", name="ck_product_prospect_owner_confirmed"),
        CheckConstraint("event_source = 'owner_attestation'", name="ck_product_prospect_event_source"),
        CheckConstraint(
            "(stage = 'paid_pilot_accepted' AND commercial_pilot_id IS NOT NULL) OR "
            "(stage <> 'paid_pilot_accepted' AND commercial_pilot_id IS NULL)",
            name="ck_product_prospect_accepted_pilot_link",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    product_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_products.id", ondelete="CASCADE"),
        nullable=False,
    )
    plan_id: Mapped[str] = mapped_column(String(16), nullable=False)
    prospect_reference: Mapped[str] = mapped_column(String(80), nullable=False)
    event_reference: Mapped[str] = mapped_column(String(120), nullable=False)
    channel_id: Mapped[str] = mapped_column(String(40), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    buyer_segment: Mapped[str] = mapped_column(String(200), nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    evidence_note: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    owner_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    event_source: Mapped[str] = mapped_column(
        String(32),
        default="owner_attestation",
        server_default="owner_attestation",
        nullable=False,
    )
    commercial_pilot_id: Mapped[str | None] = mapped_column(
        ForeignKey("workspace_product_commercial_pilots.id", ondelete="CASCADE"),
        nullable=True,
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )


class WorkspaceAsset(Base):
    """Binary image, video or audio assets returned by agent-connected services."""

    __tablename__ = "workspace_assets"
    __table_args__ = (
        Index("ix_workspace_assets_created_at", "created_at"),
        Index("ix_workspace_assets_run_id", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    data: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    agent_name: Mapped[str] = mapped_column(String(120), default="Agent", nullable=False)
    integration_name: Mapped[str] = mapped_column(String(120), default="External service", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



class WorkspaceRepository(Base):
    """Persistent workspace-wide, group-shared, or single-agent-private repository."""

    __tablename__ = "workspace_repositories"
    __table_args__ = (
        Index("ix_workspace_repositories_scope_updated", "scope", "updated_at"),
        UniqueConstraint("owner_agent_id", name="uq_workspace_repositories_owner_agent"),
        CheckConstraint(
            "(scope = 'agent' AND owner_agent_id IS NOT NULL) OR "
            "(scope IN ('group', 'workspace', 'user_shared', 'ecosystem') AND owner_agent_id IS NULL)",
            name="ck_workspace_repositories_owner_scope",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    scope: Mapped[str] = mapped_column(String(24), default="group", nullable=False)
    # Non-null only for scope="agent"; a unique owner enforces one private repo per agent.
    owner_agent_id: Mapped[str | None] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"), nullable=True
    )
    agent_ids: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WorkspaceRepositoryFile(Base):
    """A binary-safe file stored within a shared workflow-agent repository."""

    __tablename__ = "workspace_repository_files"
    __table_args__ = (
        UniqueConstraint("repository_id", "path", name="uq_workspace_repository_file_path"),
        Index("ix_workspace_repository_files_repository_created", "repository_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    repository_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(160), default="application/octet-stream", nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, server_default="1", nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="upload", nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploader_name: Mapped[str] = mapped_column(String(180), default="Workspace user", nullable=False)
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    agent_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WorkspaceRepositoryFileVersion(Base):
    """Immutable snapshot of a prior shared-repository file version."""

    __tablename__ = "workspace_repository_file_versions"
    __table_args__ = (
        UniqueConstraint(
            "repository_id", "path", "version_number",
            name="uq_workspace_repository_file_version",
        ),
        CheckConstraint("version_number >= 1", name="ck_workspace_repository_file_version_positive"),
        Index(
            "ix_workspace_repository_file_versions_repository_created",
            "repository_id", "created_at",
        ),
        Index(
            "ix_workspace_repository_file_versions_repository_path",
            "repository_id", "path", "version_number",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    repository_id: Mapped[str] = mapped_column(
        ForeignKey("workspace_repositories.id", ondelete="CASCADE"),
        nullable=False,
    )
    path: Mapped[str] = mapped_column(String(500), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(160), default="application/octet-stream", nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="upload", nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploader_name: Mapped[str] = mapped_column(String(180), default="Workspace user", nullable=False)
    agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    agent_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentMemoryEntry(Base):
    """Bounded, private working memory owned by one agent."""

    __tablename__ = "agent_memory_entries"
    __table_args__ = (
        UniqueConstraint("agent_id", "run_id", name="uq_agent_memory_agent_run"),
        Index("ix_agent_memory_agent_created", "agent_id", "created_at"),
        Index("ix_agent_memory_agent_updated", "agent_id", "updated_at"),
        Index("ix_agent_memory_agent_session_updated", "agent_id", "session_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    task: Mapped[str] = mapped_column(Text, nullable=False)
    context_summary: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    response: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="completed", server_default="completed", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)




class WorkflowMemoryEntry(Base):
    """Shared, bounded run history available to agents participating in a workflow."""

    __tablename__ = "workflow_memory_entries"
    __table_args__ = (
        UniqueConstraint(
            "workflow_id", "agent_id", "run_id",
            name="uq_workflow_memory_workflow_agent_run",
        ),
        Index("ix_workflow_memory_workflow_created", "workflow_id", "created_at"),
        Index("ix_workflow_memory_workflow_updated", "workflow_id", "updated_at"),
        Index("ix_workflow_memory_session_updated", "workflow_id", "session_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    workflow_id: Mapped[str] = mapped_column(String(36), default="workspace", server_default="workspace", nullable=False)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    task: Mapped[str] = mapped_column(Text, nullable=False)
    context_summary: Mapped[str] = mapped_column(Text, default="", server_default="", nullable=False)
    response: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="completed", server_default="completed", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

class EcosystemBudget(Base):
    """Owner-configured global budget ceiling for the agent ecosystem."""

    __tablename__ = "ecosystem_budgets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="workspace")
    currency: Mapped[str] = mapped_column(String(3), default="USD", server_default="USD", nullable=False)
    total_limit: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AgentBudgetAllocation(Base):
    """The maximum amount an agent may spend from the configured ecosystem budget."""

    __tablename__ = "agent_budget_allocations"
    __table_args__ = (
        UniqueConstraint("agent_id", name="uq_agent_budget_allocation_agent"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    allocated_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", server_default="USD", nullable=False)
    allocated_by_agent_id: Mapped[str | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class BudgetTransaction(Base):
    """An auditable, idempotent actual expense recorded by an agent."""

    __tablename__ = "budget_transactions"
    __table_args__ = (
        Index("ix_budget_transactions_agent_created", "agent_id", "created_at"),
        UniqueConstraint("idempotency_key", name="uq_budget_transaction_idempotency"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(180), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentAutonomySchedule(Base):
    """Durable recurring workflow objective configured by the workspace owner."""

    __tablename__ = "agent_autonomy_schedules"
    __table_args__ = (
        Index("ix_agent_autonomy_schedules_due", "enabled", "next_run_at"),
        Index("uq_agent_autonomy_schedules_creation_key", "creation_key", unique=True),
        Index("ix_agent_autonomy_schedules_session_id", "session_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    session_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    workflow_request: Mapped[dict] = mapped_column(JSON, nullable=False)
    creation_key: Mapped[str | None] = mapped_column(String(180), nullable=True)
    interval_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=3600)
    max_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=24)
    runs_started: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    next_run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), nullable=True
    )
    last_evaluated_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AgentUsageRecord(Base):
    """Provider-reported model token usage for one agent invocation."""

    __tablename__ = "agent_usage_records"
    __table_args__ = (
        Index("ix_agent_usage_agent_created", "agent_id", "created_at"),
        Index("ix_agent_usage_run_id", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    agent_id: Mapped[str] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    model: Mapped[str] = mapped_column(String(240), nullable=False)
    operation: Mapped[str] = mapped_column(String(40), default="completion", server_default="completion", nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class IncomeOpportunityLead(Base):
    """Durable evidence-backed opportunity lead; never proof of earned income."""

    __tablename__ = "income_opportunity_leads"
    __table_args__ = (
        Index("ix_income_opportunity_status_seen", "status", "last_seen_at"),
        Index("ix_income_opportunity_category_seen", "category", "last_seen_at"),
        Index("ix_income_opportunity_expiry_status", "expires_at_utc", "status"),
        CheckConstraint(
            "gross_payout IS NULL OR gross_payout >= 0",
            name="ck_income_opportunity_nonnegative_payout",
        ),
        CheckConstraint(
            "estimated_hours IS NULL OR estimated_hours > 0",
            name="ck_income_opportunity_positive_hours",
        ),
    )

    # The primary key is a SHA-256 digest of the canonical public source URL.
    # It provides deterministic deduplication across agents and repeated runs.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False, default="unspecified")
    source_name: Mapped[str] = mapped_column(String(120), nullable=False)
    source_url: Mapped[str] = mapped_column(String(2000), nullable=False)
    evidence_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    evidence_title: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    evidence_excerpt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    published_at: Mapped[str | None] = mapped_column(String(80), nullable=True)
    expires_at: Mapped[str | None] = mapped_column(String(80), nullable=True)
    expires_at_utc: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    gross_payout: Mapped[Decimal | None] = mapped_column(Numeric(24, 6), nullable=True)
    payout_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    estimated_hours: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    payment_terms: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payment_timing: Mapped[str | None] = mapped_column(String(200), nullable=True)
    eligibility: Mapped[str | None] = mapped_column(String(500), nullable=True)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    required_capabilities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    economics_complete: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="discovered", server_default="discovered")
    actual_income_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    assessment: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    assessment_evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    last_run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"), nullable=True)
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class IncomeLedgerEntry(Base):
    """Durable, idempotent record of an authenticated inbound payout event."""

    __tablename__ = "income_ledger_entries"
    __table_args__ = (
        UniqueConstraint("provider", "provider_event_id", name="uq_income_ledger_provider_event"),
        Index("ix_income_ledger_status_occurred", "status", "occurred_at"),
        Index("ix_income_ledger_transaction_id", "provider", "provider_transaction_id"),
        Index("ix_income_ledger_invoice_link", "income_opportunity_id", "invoice_id"),
        CheckConstraint("amount > 0", name="ck_income_ledger_positive_amount"),
        CheckConstraint(
            "(invoice_id IS NULL AND income_opportunity_id IS NULL) OR "
            "(invoice_id IS NOT NULL AND income_opportunity_id IS NOT NULL)",
            name="ck_income_ledger_invoice_link_pair",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    provider: Mapped[str] = mapped_column(String(100), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(200), nullable=False)
    provider_transaction_id: Mapped[str] = mapped_column(String(200), nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 6), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending", server_default="pending")
    destination_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    destination_status: Mapped[str | None] = mapped_column(String(24), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    signature_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    actual_income_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    # A verified receipt can be allocated to one opportunity invoice only.
    invoice_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    income_opportunity_id: Mapped[str | None] = mapped_column(
        ForeignKey("income_opportunity_leads.id", name="fk_income_ledger_income_opportunity", ondelete="RESTRICT"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class IncomeLedgerTransactionGuard(Base):
    """Stable serialization row for all provider events on one transaction.

    The row is inserted idempotently and then selected FOR UPDATE in the same
    database transaction as the payout event. This closes the empty-set locking
    gap where two first-time events otherwise have no ledger row to lock.
    """

    __tablename__ = "income_ledger_transaction_guards"

    provider: Mapped[str] = mapped_column(String(100), primary_key=True)
    provider_transaction_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utcnow,
        server_default=func.now(),
        nullable=False,
    )


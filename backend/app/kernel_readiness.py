"""Operational readiness diagnostics for the AI ecosystem kernel.

The readiness report is intentionally metadata-only: it never returns credentials,
agent prompts, integration URLs, repository contents, or user data.
"""
from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def current_alembic_heads() -> list[str]:
    """Return migration heads from this checkout, independent of process CWD."""
    migration_dir = Path(__file__).resolve().parent.parent / "alembic"
    config = Config()
    config.set_main_option("script_location", str(migration_dir))
    return sorted(ScriptDirectory.from_config(config).get_heads())


def build_kernel_readiness_report(
    *,
    database_ok: bool,
    current_revisions: list[str],
    head_revisions: list[str],
    enabled_agents: int | None,
    configured_model_providers: int | None,
    agents_with_configured_model_provider: int | None,
    unreadable_provider_credentials: int | None,
    connected_tools: int | None,
    private_repositories: int | None,
    agents_with_private_repositories: int | None,
    shared_repositories: int | None,
    workflow_mode: str | None,
    auto_spawn_enabled: bool | None,
    built_in_job_search_sources: list[str] | None = None,
    web_research_configured: bool | None = None,
    enabled_agents_with_web_research: int | None = None,
    web_research_agents_with_configured_model_provider: int | None = None,
    income_leads_total: int | None = None,
    income_open_research_leads: int | None = None,
    income_expired_leads: int | None = None,
    income_economics_complete_leads: int | None = None,
    workspace_products_total: int | None = None,
    buyer_validation_events_total: int | None = None,
    buyer_validation_positive_events_total: int | None = None,
    channel_measurements_total: int | None = None,
    prospect_stage_events_total: int | None = None,
    accepted_paid_pilots_total: int | None = None,
    verified_income_receipts_total: int | None = None,
) -> dict:
    """Build a safe, operator-facing report without exposing workspace data."""
    current = sorted(set(str(item) for item in current_revisions))
    heads = sorted(set(str(item) for item in head_revisions))
    schema_current = bool(heads) and current == heads

    mode = str(workflow_mode or "unsupervised").strip().lower()
    if mode not in {"supervised", "unsupervised"}:
        mode = "unknown"

    def component_status(value: int | None) -> str:
        if value is None:
            return "not_checked"
        return "configured" if value > 0 else "needs_configuration"

    warnings: list[str] = []
    if not database_ok:
        warnings.append("The database is unavailable.")
    elif not schema_current:
        warnings.append("Database migrations are not at the current application head.")
    if schema_current and enabled_agents == 0:
        warnings.append("Create or enable at least one agent before executing workflows.")
    if schema_current and configured_model_providers == 0:
        warnings.append("Configure an enabled language-model provider before executing agents.")
    if schema_current and connected_tools == 0:
        warnings.append(
            "No external tool integrations are connected; built-in and local capabilities may still be available."
        )
    provider_credential_integrity_status = (
        "not_checked"
        if unreadable_provider_credentials is None
        else "unreadable"
        if unreadable_provider_credentials > 0
        else "valid"
    )
    if schema_current and unreadable_provider_credentials is None:
        warnings.append(
            "Provider credential integrity could not be checked; execution readiness is withheld."
        )
    elif schema_current and unreadable_provider_credentials > 0:
        warnings.append(
            "One or more enabled providers loaded by normal workflows have credentials that cannot be decrypted with the current ENCRYPTION_KEY."
        )

    model_compatibility_known = (
        enabled_agents is not None
        and agents_with_configured_model_provider is not None
    )
    agents_without_configured_model_provider = (
        max(0, enabled_agents - agents_with_configured_model_provider)
        if model_compatibility_known else None
    )
    agent_model_compatibility_status = (
        "not_checked"
        if agents_without_configured_model_provider is None
        else "not_applicable"
        if enabled_agents == 0
        else "none_compatible"
        if agents_with_configured_model_provider == 0
        else "partial"
        if agents_without_configured_model_provider > 0
        else "complete"
    )
    if (
        schema_current
        and (enabled_agents or 0) > 0
        and (agents_with_configured_model_provider or 0) == 0
        and (configured_model_providers or 0) > 0
    ):
        warnings.append(
            "No enabled agent selects a model backed by an enabled, configured language-model provider."
        )
    elif schema_current and (agents_without_configured_model_provider or 0) > 0:
        warnings.append(
            "One or more enabled agents select a model without a matching enabled, configured provider."
        )

    private_repository_coverage_known = (
        enabled_agents is not None and agents_with_private_repositories is not None
    )
    missing_enabled_agent_repositories = (
        max(0, enabled_agents - agents_with_private_repositories)
        if private_repository_coverage_known else None
    )
    private_repository_coverage_status = (
        "not_checked"
        if missing_enabled_agent_repositories is None
        else "complete"
        if missing_enabled_agent_repositories == 0
        else "incomplete"
    )
    if schema_current and (missing_enabled_agent_repositories or 0) > 0:
        warnings.append(
            "One or more enabled agents lack a private repository; inspect agent repository provisioning."
        )

    income_search_setup_checked = (
        web_research_configured is not None
        and enabled_agents_with_web_research is not None
        and web_research_agents_with_configured_model_provider is not None
    )
    if schema_current and web_research_configured is False:
        warnings.append(
            "General public-web income research needs TAVILY_API_KEY; explicit job searches can still use the built-in public job feeds."
        )
    if schema_current and enabled_agents_with_web_research == 0:
        warnings.append(
            "No enabled agent has web research enabled; broad public-web research is unavailable, but explicit job searches can still use the built-in public job feeds."
        )
    elif (
        schema_current
        and (enabled_agents_with_web_research or 0) > 0
        and web_research_agents_with_configured_model_provider == 0
    ):
        warnings.append(
            "No enabled web-research agent has a configured language-model provider for broad public-web research; explicit job searches can still use the built-in public job feeds."
        )

    execution_ready = bool(
        database_ok
        and schema_current
        and (enabled_agents or 0) > 0
        and (configured_model_providers or 0) > 0
        and (agents_with_configured_model_provider or 0) > 0
        and unreadable_provider_credentials is not None
        and unreadable_provider_credentials == 0
    )
    income_scan_configuration_ready = (
        bool(
            database_ok
            and schema_current
            and execution_ready
            and web_research_configured is True
            and (enabled_agents_with_web_research or 0) > 0
            and (web_research_agents_with_configured_model_provider or 0) > 0
        )
        if income_search_setup_checked else None
    )
    job_search_sources_checked = built_in_job_search_sources is not None
    normalized_job_search_sources: list[str] = []
    seen_job_search_sources: set[str] = set()
    if job_search_sources_checked:
        for raw_name in (built_in_job_search_sources or [])[:8]:
            if not isinstance(raw_name, str):
                continue
            name = " ".join(raw_name.split())[:80]
            key = name.casefold()
            if not name or key in seen_job_search_sources:
                continue
            seen_job_search_sources.add(key)
            normalized_job_search_sources.append(name)
    job_search_adapter_status = (
        "not_checked"
        if not job_search_sources_checked
        else "available"
        if normalized_job_search_sources
        else "unavailable"
    )
    job_search_scan_ready = (
        bool(database_ok and schema_current and execution_ready and normalized_job_search_sources)
        if job_search_sources_checked else None
    )
    job_search_scan_readiness_status = (
        "not_checked"
        if job_search_scan_ready is None
        else "ready"
        if job_search_scan_ready
        else "needs_configuration"
    )

    income_queue_status = (
        "not_checked"
        if income_leads_total is None
        else "populated"
        if income_leads_total > 0
        else "empty"
    )

    value_delivery_values = {
        "workspace_products": workspace_products_total,
        "buyer_validation_events": buyer_validation_events_total,
        "positive_buyer_validation_events": buyer_validation_positive_events_total,
        "channel_measurements": channel_measurements_total,
        "prospect_stage_events": prospect_stage_events_total,
        "accepted_paid_pilots": accepted_paid_pilots_total,
        "verified_income_receipts": verified_income_receipts_total,
    }
    value_delivery_checked = all(
        type(value) is int and value >= 0
        for value in value_delivery_values.values()
    )
    value_delivery_status = "not_checked"
    value_delivery_stage = "not_checked"
    next_value_delivery_milestone = (
        "Run the current-schema readiness check before assessing value-delivery evidence."
    )
    if value_delivery_checked:
        value_delivery_status = (
            "activity_recorded"
            if any(value_delivery_values.values())
            else "no_activity_recorded"
        )
        if value_delivery_values["verified_income_receipts"] > 0:
            value_delivery_stage = "verified_cash_received"
            next_value_delivery_milestone = (
                "Scale repeatable delivery while monitoring reversals, contribution margin, and channel economics."
            )
        elif value_delivery_values["accepted_paid_pilots"] > 0:
            value_delivery_stage = "paid_pilot_accepted"
            next_value_delivery_milestone = (
                "Deliver the accepted scope, record buyer acceptance, issue the agreed invoice, and reconcile the provider receipt."
            )
        elif value_delivery_values["prospect_stage_events"] > 0:
            value_delivery_stage = "buyer_engagement"
            next_value_delivery_milestone = (
                "Qualify buyer interest and progress a suitable prospect toward an evidence-backed paid commitment."
            )
        elif value_delivery_values["channel_measurements"] > 0:
            value_delivery_stage = "market_measurement"
            next_value_delivery_milestone = (
                "Use observed channel performance to refine acquisition and buyer qualification."
            )
        elif value_delivery_values["buyer_validation_events"] > 0:
            value_delivery_stage = "buyer_validation"
            next_value_delivery_milestone = (
                "Turn validation evidence into a truthful offer and measure one suitable acquisition channel."
            )
        elif value_delivery_values["workspace_products"] > 0:
            value_delivery_stage = "deliverable_creation"
            next_value_delivery_milestone = (
                "Validate the deliverable with relevant buyers before assuming market demand."
            )
        else:
            value_delivery_stage = "not_started"
            next_value_delivery_milestone = (
                "Create the first useful deliverable and validate it against a real user or buyer problem."
            )

    def value_delivery_metric(value: int | None, meaning: str) -> dict:
        valid_count = type(value) is int and value >= 0
        return {
            "status": "not_checked" if not valid_count else "recorded" if value > 0 else "none_recorded",
            "count": value if valid_count else None,
            "meaning": meaning,
        }

    return {
        "status": "ready" if database_ok and schema_current else "not_ready",
        "execution_ready": execution_ready,
        "checks": {
            "database": {"status": "ok" if database_ok else "unavailable"},
            "schema": {
                "status": "current" if schema_current else "out_of_date",
                "current_revisions": current,
                "head_revisions": heads,
            },
            "agent_kernel": {
                "status": component_status(enabled_agents),
                "enabled_agents": enabled_agents,
            },
            "model_providers": {
                "status": component_status(configured_model_providers),
                "configured_model_providers": configured_model_providers,
                "agents_with_configured_model_provider": agents_with_configured_model_provider,
                "agents_without_configured_model_provider": agents_without_configured_model_provider,
                "agent_model_compatibility_status": agent_model_compatibility_status,
                "unreadable_provider_credentials": unreadable_provider_credentials,
                "credential_integrity_status": provider_credential_integrity_status,
            },
            "tools_repository": {
                "status": component_status(connected_tools),
                "connected_integrations": connected_tools,
                "required_for_basic_execution": False,
            },
            "data_repositories": {
                "agent_private_repositories": private_repositories,
                "enabled_agents_with_private_repositories": agents_with_private_repositories,
                "missing_enabled_agent_private_repositories": missing_enabled_agent_repositories,
                "agent_private_repository_coverage_status": private_repository_coverage_status,
                "shared_repositories": shared_repositories,
            },
            "workflow": {
                "mode": mode,
                "automatic_child_agent_creation_enabled": auto_spawn_enabled,
            },
            "job_search": {
                "adapter_status": job_search_adapter_status,
                "available_sources": normalized_job_search_sources,
                "authentication_required": False,
                "explicit_job_search_intent_required": True,
                "scan_readiness_status": job_search_scan_readiness_status,
                "scan_ready": job_search_scan_ready,
                "live_connectivity": "not_tested",
            },
            "value_delivery": {
                "status": value_delivery_status,
                "evidence_stage": value_delivery_stage,
                "creation": value_delivery_metric(
                    workspace_products_total,
                    "Saved product or deliverable records; not proof of external publication.",
                ),
                "buyer_validation": {
                    "status": (
                        "not_checked"
                        if not value_delivery_checked
                        else "recorded"
                        if buyer_validation_events_total > 0
                        else "none_recorded"
                    ),
                    "owner_attested_events": (
                        buyer_validation_events_total if value_delivery_checked else None
                    ),
                    "positive_owner_attested_events": (
                        buyer_validation_positive_events_total if value_delivery_checked else None
                    ),
                    "independent_market_verification": "not_established_by_record_counts",
                },
                "market_activity": {
                    "channel_measurements": value_delivery_metric(
                        channel_measurements_total,
                        "Owner-attested channel measurement snapshots; not independently audited traffic.",
                    ),
                    "prospect_stage_events": value_delivery_metric(
                        prospect_stage_events_total,
                        "Owner-attested prospect progression events; not unique independently verified buyers.",
                    ),
                },
                "commercial_commitments": value_delivery_metric(
                    accepted_paid_pilots_total,
                    "Owner-confirmed accepted paid-pilot records; not proof of completed delivery or payment.",
                ),
                "cash_realization": value_delivery_metric(
                    verified_income_receipts_total,
                    "Received ledger entries with verified provider signature and verified receipt status.",
                ),
                "next_milestone": next_value_delivery_milestone,
                "evidence_boundary": (
                    "Counts summarize records, not market size, independent demand, customer retention, or profitability. "
                    "Only signature-verified received ledger entries count as realized cash."
                ),
            },
            "income_discovery": {
                "configuration_status": (
                    "not_checked"
                    if income_scan_configuration_ready is None
                    else "ready"
                    if income_scan_configuration_ready
                    else "needs_configuration"
                ),
                "configuration_ready": income_scan_configuration_ready,
                "search_provider": "tavily",
                "search_provider_configured": web_research_configured,
                "enabled_agents_with_web_research": enabled_agents_with_web_research,
                "web_research_agents_with_configured_model_provider": (
                    web_research_agents_with_configured_model_provider
                ),
                "live_search_connectivity": "not_tested",
                "queue": {
                    "status": income_queue_status,
                    "total_leads": income_leads_total,
                    "open_research_leads": income_open_research_leads,
                    "expired_leads": income_expired_leads,
                    "economics_complete_leads": income_economics_complete_leads,
                },
            },
        },
        "warnings": warnings,
        "privacy": "Counts and configuration state only; secrets, prompts, URLs, and repository data are never returned.",
    }

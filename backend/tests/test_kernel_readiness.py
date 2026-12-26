import asyncio
import json
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main

from app.kernel_readiness import build_kernel_readiness_report
from app.models import (
    Agent,
    Base,
    IncomeLedgerEntry,
    IncomeOpportunityLead,
    Provider,
    WorkflowDiagram,
    WorkspaceProduct,
    WorkspaceProductChannelPerformanceSnapshot,
    WorkspaceProductProspectStageEvent,
    WorkspaceProductValidationEvidence,
    WorkspaceRepository,
)
from app.income_discovery_runtime import BUILT_IN_JOB_SEARCH_SOURCES


def _report(**overrides):
    values = {
        "database_ok": True,
        "current_revisions": ["0064_income_ledger_destination_status"],
        "head_revisions": ["0064_income_ledger_destination_status"],
        "enabled_agents": 3,
        "configured_model_providers": 1,
        "agents_with_configured_model_provider": 3,
        "unreadable_provider_credentials": 0,
        "connected_tools": 2,
        "private_repositories": 3,
        "agents_with_private_repositories": 3,
        "shared_repositories": 1,
        "workflow_mode": "supervised",
        "auto_spawn_enabled": True,
        "built_in_job_search_sources": list(BUILT_IN_JOB_SEARCH_SOURCES),
        "web_research_configured": True,
        "enabled_agents_with_web_research": 3,
        "web_research_agents_with_configured_model_provider": 3,
        "income_leads_total": 8,
        "income_open_research_leads": 5,
        "income_expired_leads": 2,
        "income_economics_complete_leads": 3,
        "workspace_products_total": 2,
        "buyer_validation_events_total": 5,
        "buyer_validation_positive_events_total": 3,
        "channel_measurements_total": 4,
        "prospect_stage_events_total": 7,
        "accepted_paid_pilots_total": 1,
        "verified_income_receipts_total": 1,
    }
    values.update(overrides)
    return build_kernel_readiness_report(**values)


def test_kernel_readiness_requires_the_current_migration_head():
    # The API skips subsystem queries while the schema is stale and therefore
    # reports those checks as not_checked rather than presenting stale counts.
    report = _report(
        current_revisions=["0063_previous_revision"],
        enabled_agents=None,
        configured_model_providers=None,
        agents_with_configured_model_provider=None,
        unreadable_provider_credentials=None,
        connected_tools=None,
        private_repositories=None,
        agents_with_private_repositories=None,
        shared_repositories=None,
        workflow_mode=None,
        auto_spawn_enabled=None,
        built_in_job_search_sources=None,
        web_research_configured=None,
        enabled_agents_with_web_research=None,
        web_research_agents_with_configured_model_provider=None,
        income_leads_total=None,
        income_open_research_leads=None,
        income_expired_leads=None,
        income_economics_complete_leads=None,
    )

    assert report["status"] == "not_ready"
    assert report["execution_ready"] is False
    assert report["checks"]["schema"]["status"] == "out_of_date"
    assert report["checks"]["agent_kernel"]["status"] == "not_checked"
    assert report["checks"]["model_providers"]["status"] == "not_checked"
    assert report["checks"]["tools_repository"]["status"] == "not_checked"
    assert any("migrations" in warning for warning in report["warnings"])


def test_kernel_can_be_operationally_healthy_before_agents_are_configured():
    report = _report(enabled_agents=0, configured_model_providers=0, connected_tools=0)

    assert report["status"] == "ready"
    assert report["execution_ready"] is False
    assert report["checks"]["agent_kernel"]["status"] == "needs_configuration"
    assert report["checks"]["model_providers"]["status"] == "needs_configuration"
    assert report["checks"]["model_providers"]["credential_integrity_status"] == "valid"
    assert report["checks"]["tools_repository"]["required_for_basic_execution"] is False


def test_execution_readiness_requires_a_provider_matching_an_enabled_agent_model():
    report = _report(
        enabled_agents=3,
        configured_model_providers=1,
        agents_with_configured_model_provider=0,
    )

    assert report["status"] == "ready"
    assert report["execution_ready"] is False
    assert report["checks"]["model_providers"] == {
        "status": "configured",
        "configured_model_providers": 1,
        "agents_with_configured_model_provider": 0,
        "agents_without_configured_model_provider": 3,
        "agent_model_compatibility_status": "none_compatible",
        "unreadable_provider_credentials": 0,
        "credential_integrity_status": "valid",
    }
    assert any(
        "No enabled agent selects a model" in warning
        for warning in report["warnings"]
    )


def test_partial_agent_model_coverage_is_reported_without_hiding_runnable_agents():
    report = _report(
        enabled_agents=3,
        configured_model_providers=1,
        agents_with_configured_model_provider=1,
    )

    assert report["execution_ready"] is True
    assert report["checks"]["model_providers"]["agent_model_compatibility_status"] == "partial"
    assert report["checks"]["model_providers"]["agents_without_configured_model_provider"] == 2
    assert report["checks"]["model_providers"]["credential_integrity_status"] == "valid"
    assert any(
        "One or more enabled agents select a model" in warning
        for warning in report["warnings"]
    )


def test_kernel_readiness_reports_all_core_subsystems_without_leaking_data():
    report = _report()

    assert report["status"] == "ready"
    assert report["execution_ready"] is True
    assert report["checks"]["schema"]["status"] == "current"
    assert report["checks"]["agent_kernel"]["enabled_agents"] == 3
    assert report["checks"]["model_providers"] == {
        "status": "configured",
        "configured_model_providers": 1,
        "agents_with_configured_model_provider": 3,
        "agents_without_configured_model_provider": 0,
        "agent_model_compatibility_status": "complete",
        "unreadable_provider_credentials": 0,
        "credential_integrity_status": "valid",
    }
    assert report["checks"]["tools_repository"]["connected_integrations"] == 2
    assert report["checks"]["data_repositories"] == {
        "agent_private_repositories": 3,
        "enabled_agents_with_private_repositories": 3,
        "missing_enabled_agent_private_repositories": 0,
        "agent_private_repository_coverage_status": "complete",
        "shared_repositories": 1,
    }
    assert report["checks"]["workflow"] == {
        "mode": "supervised",
        "automatic_child_agent_creation_enabled": True,
    }
    assert report["checks"]["job_search"] == {
        "adapter_status": "available",
        "available_sources": list(BUILT_IN_JOB_SEARCH_SOURCES),
        "authentication_required": False,
        "explicit_job_search_intent_required": True,
        "scan_readiness_status": "ready",
        "scan_ready": True,
        "live_connectivity": "not_tested",
    }
    assert report["checks"]["value_delivery"] == {
        "status": "activity_recorded",
        "evidence_stage": "verified_cash_received",
        "creation": {
            "status": "recorded",
            "count": 2,
            "meaning": "Saved product or deliverable records; not proof of external publication.",
        },
        "buyer_validation": {
            "status": "recorded",
            "owner_attested_events": 5,
            "positive_owner_attested_events": 3,
            "independent_market_verification": "not_established_by_record_counts",
        },
        "market_activity": {
            "channel_measurements": {
                "status": "recorded",
                "count": 4,
                "meaning": "Owner-attested channel measurement snapshots; not independently audited traffic.",
            },
            "prospect_stage_events": {
                "status": "recorded",
                "count": 7,
                "meaning": "Owner-attested prospect progression events; not unique independently verified buyers.",
            },
        },
        "commercial_commitments": {
            "status": "recorded",
            "count": 1,
            "meaning": "Owner-confirmed accepted paid-pilot records; not proof of completed delivery or payment.",
        },
        "cash_realization": {
            "status": "recorded",
            "count": 1,
            "meaning": "Received ledger entries with verified provider signature and verified receipt status.",
        },
        "next_milestone": "Scale repeatable delivery while monitoring reversals, contribution margin, and channel economics.",
        "evidence_boundary": (
            "Counts summarize records, not market size, independent demand, customer retention, or profitability. "
            "Only signature-verified received ledger entries count as realized cash."
        ),
    }
    assert report["checks"]["income_discovery"] == {
        "configuration_status": "ready",
        "configuration_ready": True,
        "search_provider": "tavily",
        "search_provider_configured": True,
        "enabled_agents_with_web_research": 3,
        "web_research_agents_with_configured_model_provider": 3,
        "live_search_connectivity": "not_tested",
        "queue": {
            "status": "populated",
            "total_leads": 8,
            "open_research_leads": 5,
            "expired_leads": 2,
            "economics_complete_leads": 3,
        },
    }
    serialized = str(report).lower()
    assert "api_key" not in serialized
    assert "system_prompt" not in serialized
    assert "readiness-token" not in serialized
    assert "encrypted-test-value" not in serialized


def test_value_delivery_readiness_reports_paid_pilots_without_claiming_received_cash():
    report = _report(
        workspace_products_total=4,
        buyer_validation_events_total=2,
        buyer_validation_positive_events_total=1,
        channel_measurements_total=3,
        prospect_stage_events_total=5,
        accepted_paid_pilots_total=2,
        verified_income_receipts_total=0,
    )
    value_delivery = report["checks"]["value_delivery"]
    assert value_delivery["status"] == "activity_recorded"
    assert value_delivery["evidence_stage"] == "paid_pilot_accepted"
    assert value_delivery["commercial_commitments"]["count"] == 2
    assert value_delivery["cash_realization"]["status"] == "none_recorded"
    assert value_delivery["next_milestone"].startswith("Deliver the accepted scope")
    assert "not proof of completed delivery or payment" in value_delivery["commercial_commitments"]["meaning"]


def test_value_delivery_readiness_does_not_claim_activity_without_any_records():
    report = _report(
        workspace_products_total=0,
        buyer_validation_events_total=0,
        buyer_validation_positive_events_total=0,
        channel_measurements_total=0,
        prospect_stage_events_total=0,
        accepted_paid_pilots_total=0,
        verified_income_receipts_total=0,
    )
    value_delivery = report["checks"]["value_delivery"]
    assert value_delivery["status"] == "no_activity_recorded"
    assert value_delivery["evidence_stage"] == "not_started"
    assert value_delivery["creation"]["status"] == "none_recorded"
    assert value_delivery["cash_realization"]["status"] == "none_recorded"
    assert value_delivery["next_milestone"].startswith("Create the first useful deliverable")


def test_readiness_reports_provider_credentials_that_cannot_be_decrypted():
    report = _report(unreadable_provider_credentials=2)

    assert report["execution_ready"] is False
    assert report["checks"]["model_providers"]["unreadable_provider_credentials"] == 2
    assert report["checks"]["model_providers"]["credential_integrity_status"] == "unreadable"
    assert any("cannot be decrypted" in warning for warning in report["warnings"])
    serialized = json.dumps(report).lower()
    assert "readiness-token" not in serialized
    assert "api_key" not in serialized


def test_execution_readiness_is_withheld_when_provider_credential_integrity_is_not_checked():
    report = _report(unreadable_provider_credentials=None)

    assert report["status"] == "ready"
    assert report["execution_ready"] is False
    assert report["checks"]["model_providers"]["credential_integrity_status"] == "not_checked"
    assert any(
        "credential integrity could not be checked" in warning.lower()
        for warning in report["warnings"]
    )


def test_readiness_normalizes_unknown_workflow_modes_and_reports_missing_private_repos():
    report = _report(
        workflow_mode="unexpected-mode",
        private_repositories=8,
        agents_with_private_repositories=2,
    )

    assert report["checks"]["workflow"]["mode"] == "unknown"
    assert report["checks"]["data_repositories"]["missing_enabled_agent_private_repositories"] == 1
    assert report["checks"]["data_repositories"]["agent_private_repository_coverage_status"] == "incomplete"
    assert any("enabled agents lack a private repository" in warning for warning in report["warnings"])


def test_empty_migration_heads_never_mark_the_kernel_ready():
    report = _report(current_revisions=[], head_revisions=[])

    assert report["status"] == "not_ready"
    assert report["execution_ready"] is False
    assert report["checks"]["schema"]["status"] == "out_of_date"


def test_multiple_migration_heads_are_compared_as_a_normalized_set():
    report = _report(
        current_revisions=["head-b", "head-a", "head-a"],
        head_revisions=["head-a", "head-b"],
    )

    assert report["status"] == "ready"
    assert report["checks"]["schema"] == {
        "status": "current",
        "current_revisions": ["head-a", "head-b"],
        "head_revisions": ["head-a", "head-b"],
    }


def test_database_failure_is_not_reported_as_ready():
    report = _report(database_ok=False)

    assert report["status"] == "not_ready"
    assert report["execution_ready"] is False
    assert report["checks"]["database"]["status"] == "unavailable"


def test_private_repository_coverage_uses_enabled_agent_owners_not_total_repository_count():
    report = _report(
        enabled_agents=4,
        private_repositories=7,
        agents_with_private_repositories=3,
    )

    repositories = report["checks"]["data_repositories"]
    assert repositories["agent_private_repositories"] == 7
    assert repositories["enabled_agents_with_private_repositories"] == 3
    assert repositories["missing_enabled_agent_private_repositories"] == 1
    assert repositories["agent_private_repository_coverage_status"] == "incomplete"
    assert report["execution_ready"] is True



def test_readiness_endpoint_reports_real_private_repository_coverage(monkeypatch):
    revision = "0064_income_ledger_destination_status"
    monkeypatch.setattr(main, "current_alembic_heads", lambda: [revision])
    monkeypatch.setattr(main, "decrypt_secret", lambda _ciphertext: "readiness-token")
    monkeypatch.setattr(main.settings, "tavily_api_key", "tavily-readiness-token")
    session = SimpleNamespace(
        execute=AsyncMock(side_effect=[
            None,
            SimpleNamespace(all=lambda: [("agent", 4), ("group", 2), ("ecosystem", 1)]),
            SimpleNamespace(all=lambda: [
                ("discovered", 5), ("assessed", 1), ("expired", 2),
            ]),
            SimpleNamespace(one=lambda: SimpleNamespace(
                workspace_products=2,
                buyer_validation_events=3,
                positive_buyer_validation_events=2,
                channel_measurements=1,
                prospect_stage_events=4,
                accepted_paid_pilots=1,
                verified_income_receipts=1,
            )),
        ]),
        scalars=AsyncMock(side_effect=[
            SimpleNamespace(all=lambda: [revision]),
            SimpleNamespace(all=lambda: [
                "openai/model-a", "ollama/model-b",
                "stub/model-c", "unconfigured/model-d",
            ]),
            SimpleNamespace(all=lambda: [
                "openai/model-a", "stub/model-c",
            ]),
            SimpleNamespace(all=lambda: [
                SimpleNamespace(
                    provider_type="openai",
                    api_key_encrypted="opaque-ciphertext",
                    api_base=None,
                ),
                SimpleNamespace(
                    provider_type="ollama",
                    api_key_encrypted=None,
                    api_base="http://ollama:11434",
                ),
            ]),
        ]),
        scalar=AsyncMock(side_effect=[2, 3, 4]),
        get=AsyncMock(return_value=SimpleNamespace(
            operating_mode="supervised",
            auto_spawn_enabled=True,
        )),
    )

    response = asyncio.run(main.kernel_readiness(session))
    report = json.loads(response.body)

    assert response.status_code == 200
    assert report["status"] == "ready"
    assert report["execution_ready"] is True
    assert report["checks"]["job_search"] == {
        "adapter_status": "available",
        "available_sources": list(BUILT_IN_JOB_SEARCH_SOURCES),
        "authentication_required": False,
        "explicit_job_search_intent_required": True,
        "scan_readiness_status": "ready",
        "scan_ready": True,
        "live_connectivity": "not_tested",
    }
    assert report["checks"]["agent_kernel"]["enabled_agents"] == 4
    assert report["checks"]["value_delivery"]["evidence_stage"] == "verified_cash_received"
    assert report["checks"]["value_delivery"]["creation"]["count"] == 2
    assert report["checks"]["value_delivery"]["buyer_validation"]["owner_attested_events"] == 3
    assert report["checks"]["value_delivery"]["market_activity"]["prospect_stage_events"]["count"] == 4
    assert report["checks"]["value_delivery"]["commercial_commitments"]["count"] == 1
    assert report["checks"]["value_delivery"]["cash_realization"]["count"] == 1
    assert report["checks"]["model_providers"] == {
        "status": "configured",
        "configured_model_providers": 2,
        "agents_with_configured_model_provider": 2,
        "agents_without_configured_model_provider": 2,
        "agent_model_compatibility_status": "partial",
        "unreadable_provider_credentials": 0,
        "credential_integrity_status": "valid",
    }
    assert report["checks"]["data_repositories"] == {
        "agent_private_repositories": 4,
        "enabled_agents_with_private_repositories": 3,
        "missing_enabled_agent_private_repositories": 1,
        "agent_private_repository_coverage_status": "incomplete",
        "shared_repositories": 3,
    }
    assert report["checks"]["income_discovery"] == {
        "configuration_status": "ready",
        "configuration_ready": True,
        "search_provider": "tavily",
        "search_provider_configured": True,
        "enabled_agents_with_web_research": 2,
        "web_research_agents_with_configured_model_provider": 1,
        "live_search_connectivity": "not_tested",
        "queue": {
            "status": "populated",
            "total_leads": 8,
            "open_research_leads": 6,
            "expired_leads": 2,
            "economics_complete_leads": 4,
        },
    }
    assert any("enabled agents lack a private repository" in item for item in report["warnings"])
    serialized = json.dumps(report).lower()
    assert "api_key" not in serialized
    assert "system_prompt" not in serialized
    assert "readiness-token" not in serialized
    assert "encrypted-test-value" not in serialized
    assert "fal-readiness-token" not in serialized


def test_readiness_endpoint_returns_service_unavailable_for_stale_schema(monkeypatch):
    monkeypatch.setattr(main, "current_alembic_heads", lambda: ["current-head"])
    session = SimpleNamespace(
        execute=AsyncMock(return_value=None),
        scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: ["old-head"])),
        scalar=AsyncMock(),
        get=AsyncMock(),
    )

    response = asyncio.run(main.kernel_readiness(session))
    report = json.loads(response.body)

    assert response.status_code == 503
    assert report["status"] == "not_ready"
    assert report["execution_ready"] is False
    assert report["checks"]["schema"]["status"] == "out_of_date"
    session.scalar.assert_not_awaited()
    session.get.assert_not_awaited()


def test_readiness_endpoint_returns_service_unavailable_when_database_is_down():
    session = SimpleNamespace(
        execute=AsyncMock(side_effect=SQLAlchemyError("database unavailable"))
    )

    with pytest.raises(main.HTTPException) as error:
        asyncio.run(main.kernel_readiness(session))

    assert error.value.status_code == 503
    assert error.value.detail == "Database is unavailable."



def test_readiness_endpoint_counts_enabled_private_owners_from_database(monkeypatch):
    monkeypatch.setattr(
        main.settings,
        "encryption_key",
        Fernet.generate_key().decode("utf-8"),
    )
    monkeypatch.setattr(main.settings, "tavily_api_key", "tavily-test-key")

    async def scenario():
        revision = "0065_income_opportunity_expiry_utc"
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
                await connection.execute(text(
                    "CREATE TABLE alembic_version (version_num VARCHAR(128) NOT NULL)"
                ))
                await connection.execute(
                    text("INSERT INTO alembic_version (version_num) VALUES (:revision)"),
                    {"revision": revision},
                )

            async with sessions() as session:
                session.add_all([
                    Agent(
                        id="enabled-agent-with-repository",
                        name="Enabled agent with repository",
                        model="openai/readiness",
                        system_prompt="",
                        enabled=True,
                    ),
                    Agent(
                        id="enabled-agent-without-repository",
                        name="Enabled agent without repository",
                        model="stub/readiness",
                        system_prompt="",
                        enabled=True,
                    ),
                    Agent(
                        id="enabled-agent-ollama-unconfigured",
                        name="Enabled agent with an unconfigured Ollama provider",
                        model="ollama/readiness",
                        system_prompt="",
                        enabled=True,
                    ),
                    Agent(
                        id="disabled-agent-with-repository",
                        name="Disabled agent with repository",
                        model="openai/readiness",
                        system_prompt="",
                        enabled=False,
                    ),
                    Provider(
                        id="readiness-provider",
                        provider_type="openai",
                        name="OpenAI",
                        api_key_encrypted="encrypted-test-value",
                        enabled=True,
                    ),
                    Provider(
                        id="readiness-ollama-provider",
                        provider_type="ollama",
                        name="Ollama",
                        # A saved but unreadable key fails runtime provider loading.
                        api_key_encrypted="encrypted-test-value",
                        api_base=None,
                        enabled=True,
                    ),
                    Provider(
                        id="readiness-fal-provider",
                        provider_type="fal",
                        name="Image and video service",
                        api_key_encrypted="encrypted-test-value",
                        enabled=True,
                    ),
                    WorkspaceRepository(
                        id="private-enabled",
                        name="Enabled agent private repository",
                        scope="agent",
                        owner_agent_id="enabled-agent-with-repository",
                    ),
                    WorkspaceRepository(
                        id="private-disabled",
                        name="Disabled agent private repository",
                        scope="agent",
                        owner_agent_id="disabled-agent-with-repository",
                    ),
                    WorkspaceRepository(
                        id="shared-group",
                        name="Group repository",
                        scope="group",
                    ),
                    WorkspaceRepository(
                        id="shared-ecosystem",
                        name="Ecosystem repository",
                        scope="ecosystem",
                    ),
                    WorkflowDiagram(
                        id="workspace",
                        operating_mode="supervised",
                        auto_spawn_enabled=True,
                    ),
                    IncomeOpportunityLead(
                        id="readiness-discovered",
                        name="Research lead",
                        category="research",
                        source_name="public-search",
                        source_url="https://jobs.example.org/readiness-discovered",
                        required_capabilities=[],
                        status="discovered",
                        economics_complete=True,
                        discovered_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                        last_seen_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                    ),
                    IncomeOpportunityLead(
                        id="readiness-expired",
                        name="Expired lead",
                        category="research",
                        source_name="public-search",
                        source_url="https://jobs.example.org/readiness-expired",
                        required_capabilities=[],
                        status="expired",
                        economics_complete=False,
                        discovered_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                        last_seen_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                    ),
                    WorkspaceProduct(
                        id="readiness-product",
                        name="Readiness value-delivery product",
                        created_by_agent_name="Readiness test",
                    ),
                    WorkspaceProductValidationEvidence(
                        id="readiness-validation",
                        product_id="readiness-product",
                        event_type="problem_interview",
                        outcome="positive",
                        buyer_segment="Independent software teams",
                        buyer_count=2,
                        evidence_note="A buyer interview documented the stated problem.",
                        occurred_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                        owner_confirmed=True,
                    ),
                    WorkspaceProductChannelPerformanceSnapshot(
                        id="readiness-channel",
                        product_id="readiness-product",
                        plan_id="0123456789abcdef",
                        measurement_reference="readiness-measurement-1",
                        channel_id="communities",
                        observed_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                        impressions=40,
                        visits=8,
                        qualified_leads=2,
                        evidence_note="Owner-attested sample channel observation.",
                        owner_confirmed=True,
                    ),
                    WorkspaceProductProspectStageEvent(
                        id="readiness-prospect",
                        product_id="readiness-product",
                        plan_id="0123456789abcdef",
                        prospect_reference="prospect-readiness-1",
                        event_reference="event-readiness-1",
                        channel_id="communities",
                        stage="qualified",
                        buyer_segment="Independent software teams",
                        observed_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                        evidence_note="Owner-confirmed qualified prospect stage.",
                        owner_confirmed=True,
                    ),
                    IncomeLedgerEntry(
                        id="readiness-receipt",
                        provider="test-provider",
                        provider_event_id="readiness-event-1",
                        provider_transaction_id="readiness-transaction-1",
                        event_type="payout",
                        amount="12.50",
                        currency="USD",
                        status="received",
                        destination_status="credited",
                        occurred_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
                        signature_verified=True,
                        actual_income_verified=True,
                    ),
                ])
                await session.commit()

                monkeypatch.setattr(main, "current_alembic_heads", lambda: [revision])
                first_response = await main.kernel_readiness(session)
                first_report = json.loads(first_response.body)

                # Repair OpenAI's encrypted credential, then configure Ollama
                # with a base URL and no API key (both paths match runtime rules).
                openai_provider = await session.get(Provider, "readiness-provider")
                openai_provider.api_key_encrypted = main.encrypt_secret("readiness-token")
                await session.commit()
                openai_response = await main.kernel_readiness(session)
                openai_report = json.loads(openai_response.body)

                ollama_provider = await session.get(
                    Provider, "readiness-ollama-provider"
                )
                ollama_provider.api_base = "http://ollama:11434"
                ollama_provider.api_key_encrypted = None
                await session.commit()
                ollama_response = await main.kernel_readiness(session)
                ollama_report = json.loads(ollama_response.body)

                fal_provider = await session.get(Provider, "readiness-fal-provider")
                fal_provider.api_key_encrypted = main.encrypt_secret("fal-readiness-token")
                await session.commit()
                final_response = await main.kernel_readiness(session)
                final_report = json.loads(final_response.body)
                return (
                    first_response.status_code,
                    first_report,
                    openai_response.status_code,
                    openai_report,
                    ollama_response.status_code,
                    ollama_report,
                    final_response.status_code,
                    final_report,
                )
        finally:
            await engine.dispose()

    (
        first_status_code,
        first_report,
        openai_status_code,
        openai_report,
        ollama_status_code,
        ollama_report,
        final_status_code,
        final_report,
    ) = asyncio.run(scenario())

    assert first_status_code == 200
    assert first_report["execution_ready"] is False
    assert first_report["checks"]["model_providers"] == {
        "status": "needs_configuration",
        "configured_model_providers": 0,
        "agents_with_configured_model_provider": 0,
        "agents_without_configured_model_provider": 3,
        "agent_model_compatibility_status": "none_compatible",
        "unreadable_provider_credentials": 3,
        "credential_integrity_status": "unreadable",
    }
    assert any("cannot be decrypted" in item for item in first_report["warnings"])
    assert "readiness-token" not in json.dumps(first_report)

    assert openai_status_code == 200
    assert openai_report["execution_ready"] is False
    assert openai_report["checks"]["agent_kernel"]["enabled_agents"] == 3
    assert openai_report["checks"]["model_providers"] == {
        "status": "configured",
        "configured_model_providers": 1,
        "agents_with_configured_model_provider": 1,
        "agents_without_configured_model_provider": 2,
        "agent_model_compatibility_status": "partial",
        "unreadable_provider_credentials": 2,
        "credential_integrity_status": "unreadable",
    }

    assert ollama_status_code == 200
    assert ollama_report["execution_ready"] is False
    assert ollama_report["checks"]["model_providers"] == {
        "status": "configured",
        "configured_model_providers": 2,
        "agents_with_configured_model_provider": 2,
        "agents_without_configured_model_provider": 1,
        "agent_model_compatibility_status": "partial",
        "unreadable_provider_credentials": 1,
        "credential_integrity_status": "unreadable",
    }

    assert final_status_code == 200
    assert final_report["execution_ready"] is True
    assert final_report["checks"]["model_providers"] == {
        "status": "configured",
        "configured_model_providers": 2,
        "agents_with_configured_model_provider": 2,
        "agents_without_configured_model_provider": 1,
        "agent_model_compatibility_status": "partial",
        "unreadable_provider_credentials": 0,
        "credential_integrity_status": "valid",
    }
    assert final_report["checks"]["data_repositories"] == {
        "agent_private_repositories": 2,
        "enabled_agents_with_private_repositories": 1,
        "missing_enabled_agent_private_repositories": 2,
        "agent_private_repository_coverage_status": "incomplete",
        "shared_repositories": 2,
    }
    assert final_report["checks"]["income_discovery"]["configuration_ready"] is True
    assert final_report["checks"]["income_discovery"]["search_provider_configured"] is True
    assert final_report["checks"]["income_discovery"]["enabled_agents_with_web_research"] == 3
    assert final_report["checks"]["income_discovery"]["web_research_agents_with_configured_model_provider"] == 2
    assert final_report["checks"]["income_discovery"]["queue"] == {
        "status": "populated",
        "total_leads": 2,
        "open_research_leads": 1,
        "expired_leads": 1,
        "economics_complete_leads": 1,
    }
    value_delivery = final_report["checks"]["value_delivery"]
    assert value_delivery["status"] == "activity_recorded"
    assert value_delivery["evidence_stage"] == "verified_cash_received"
    assert value_delivery["creation"]["count"] == 1
    assert value_delivery["buyer_validation"]["owner_attested_events"] == 1
    assert value_delivery["buyer_validation"]["positive_owner_attested_events"] == 1
    assert value_delivery["market_activity"]["channel_measurements"]["count"] == 1
    assert value_delivery["market_activity"]["prospect_stage_events"]["count"] == 1
    assert value_delivery["commercial_commitments"]["count"] == 0
    assert value_delivery["cash_realization"]["count"] == 1


def test_income_discovery_readiness_is_separate_from_general_execution_readiness():
    report = _report(web_research_configured=False)

    assert report["execution_ready"] is True
    assert report["checks"]["income_discovery"]["configuration_ready"] is False
    assert report["checks"]["income_discovery"]["configuration_status"] == "needs_configuration"
    assert report["checks"]["income_discovery"]["search_provider_configured"] is False
    assert report["checks"]["job_search"]["adapter_status"] == "available"
    assert report["checks"]["job_search"]["available_sources"] == list(BUILT_IN_JOB_SEARCH_SOURCES)
    assert report["checks"]["job_search"]["scan_ready"] is True
    assert report["checks"]["job_search"]["scan_readiness_status"] == "ready"
    assert any("General public-web income research needs TAVILY_API_KEY" in item for item in report["warnings"])
    assert any("explicit job searches can still use" in item for item in report["warnings"])


def test_income_discovery_requires_a_web_research_agent_with_a_configured_model():
    report = _report(
        enabled_agents_with_web_research=2,
        web_research_agents_with_configured_model_provider=0,
    )

    assert report["execution_ready"] is True
    assert report["checks"]["income_discovery"]["configuration_ready"] is False
    assert report["checks"]["job_search"]["scan_ready"] is True
    assert any("web-research agent has a configured" in item for item in report["warnings"])


def test_income_discovery_readiness_is_not_checked_for_a_stale_schema():
    report = _report(
        current_revisions=["old"],
        web_research_configured=None,
        enabled_agents_with_web_research=None,
        web_research_agents_with_configured_model_provider=None,
        built_in_job_search_sources=None,
        income_leads_total=None,
        income_open_research_leads=None,
        income_expired_leads=None,
        income_economics_complete_leads=None,
        workspace_products_total=None,
        buyer_validation_events_total=None,
        buyer_validation_positive_events_total=None,
        channel_measurements_total=None,
        prospect_stage_events_total=None,
        accepted_paid_pilots_total=None,
        verified_income_receipts_total=None,
    )

    assert report["checks"]["value_delivery"]["status"] == "not_checked"
    assert report["checks"]["value_delivery"]["evidence_stage"] == "not_checked"
    assert report["checks"]["job_search"]["adapter_status"] == "not_checked"
    assert report["checks"]["job_search"]["scan_readiness_status"] == "not_checked"
    assert report["checks"]["job_search"]["scan_ready"] is None
    assert report["checks"]["income_discovery"]["configuration_status"] == "not_checked"
    assert report["checks"]["income_discovery"]["configuration_ready"] is None
    assert report["checks"]["income_discovery"]["queue"]["status"] == "not_checked"



def test_job_search_readiness_is_not_claimed_without_an_available_adapter():
    report = _report(built_in_job_search_sources=[])

    assert report["checks"]["job_search"] == {
        "adapter_status": "unavailable",
        "available_sources": [],
        "authentication_required": False,
        "explicit_job_search_intent_required": True,
        "scan_readiness_status": "needs_configuration",
        "scan_ready": False,
        "live_connectivity": "not_tested",
    }


def test_job_search_readiness_requires_a_runnable_agent_but_not_tavily():
    report = _report(
        web_research_configured=False,
        agents_with_configured_model_provider=0,
        unreadable_provider_credentials=0,
    )

    assert report["checks"]["job_search"]["adapter_status"] == "available"
    assert report["checks"]["job_search"]["scan_ready"] is False
    assert report["checks"]["job_search"]["scan_readiness_status"] == "needs_configuration"


def test_job_search_source_names_are_normalized_deduplicated_and_bounded():
    report = _report(
        built_in_job_search_sources=[
            " Remote OK ",
            "remote ok",
            "",
            "Arbeitnow",
            "Extra Feed",
        ]
    )

    assert report["checks"]["job_search"]["available_sources"] == [
        "Remote OK", "Arbeitnow", "Extra Feed"
    ]

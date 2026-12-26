import asyncio
import importlib.util
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Column, MetaData, String, Table, create_engine, inspect

from app.models import WorkspaceProductProspectStageEvent
from app.prospect_pipeline import (
    ProspectPipelineError,
    append_prospect_stage_event,
    create_accepted_pilot_stage_event,
    prospect_stage_owner_confirmation_matches_task,
    prospect_stage_record_matches_task,
    summarize_product_prospect_pipeline,
)
from app.schemas import WorkspaceProductProspectStageEventIn


PLAN_ID = "a1b2c3d4e5f60718"


def _product(**overrides):
    values = {
        "id": "product-prospect-1",
        "created_by_agent_id": "agent-1",
        "name": "Reporting Toolkit",
        "files": {
            f"go-to-market/plans/{PLAN_ID}/channel-experiments.json": (
                '{"plan_id":"' + PLAN_ID + '","product_id":"product-prospect-1",'
                '"channels":[{"channel_id":"search_content"},{"channel_id":"communities"}]}'
            ),
        },
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _payload(**overrides):
    values = {
        "plan_id": PLAN_ID,
        "prospect_reference": "prospect-001",
        "event_reference": "event-prospect-001-identified",
        "channel_id": "search_content",
        "stage": "identified",
        "buyer_segment": "Independent operations consultancies",
        "observed_at": "2026-12-24T10:00:00+00:00",
        "evidence_note": "Owner-confirmed anonymised prospect record from a public channel experiment.",
        "evidence_url": "https://evidence.example.org/prospect-001",
        "owner_confirmed": True,
    }
    values.update(overrides)
    return WorkspaceProductProspectStageEventIn(**values)


class FakeSession:
    def __init__(self, scalar_results=()):
        self.scalar_results = list(scalar_results)
        self.added = []
        self.commits = 0
        self.rollbacks = 0
        self.flushes = 0
        self.refreshed = None

    async def scalar(self, statement):
        if not self.scalar_results:
            return None
        return self.scalar_results.pop(0)

    def add(self, value):
        self.added.append(value)

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1

    async def flush(self):
        self.flushes += 1

    async def refresh(self, value):
        self.refreshed = value
        if getattr(value, "recorded_at", None) is None:
            value.recorded_at = datetime(2026, 12, 24, 11, 0, tzinfo=timezone.utc)


def _event(**overrides):
    values = {
        "id": "event-id",
        "product_id": "product-prospect-1",
        "plan_id": PLAN_ID,
        "prospect_reference": "prospect-001",
        "event_reference": "event-prospect-001-identified",
        "channel_id": "search_content",
        "stage": "identified",
        "buyer_segment": "Independent operations consultancies",
        "observed_at": datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
        "evidence_note": "Owner-confirmed anonymised prospect record from a public channel experiment.",
        "evidence_url": "https://evidence.example.org/prospect-001",
        "owner_confirmed": True,
        "event_source": "owner_attestation",
        "commercial_pilot_id": None,
        "recorded_at": datetime(2026, 12, 24, 10, 1, tzinfo=timezone.utc),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_prospect_stage_schema_requires_opaque_reference_timezone_and_anonymised_evidence():
    payload = _payload()
    assert payload.prospect_reference == "prospect-001"
    assert payload.channel_id == "search_content"
    assert payload.stage == "identified"
    assert payload.observed_at == datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)

    with pytest.raises(ValueError, match="opaque reference"):
        _payload(prospect_reference="Jane Person")
    with pytest.raises(ValueError, match="opaque reference"):
        _payload(prospect_reference="jane@example.org")
    with pytest.raises(ValueError, match="names, email addresses or phone numbers"):
        _payload(buyer_segment="Alex Person alex@example.org")
    with pytest.raises(ValueError, match="names, email addresses or phone numbers"):
        _payload(evidence_note="Owner-confirmed call with +1 415 555 0199 and anonymised notes.")
    with pytest.raises(ValueError, match="timezone"):
        _payload(observed_at="2026-12-24T10:00:00")
    with pytest.raises(ValueError):
        _payload(evidence_url="https://evidence.example.org/stage?token=secret")
    with pytest.raises(ValueError):
        _payload(evidence_url="https://127.0.0.1/stage")
    with pytest.raises(ValueError):
        _payload(stage="paid_pilot_accepted")


def test_prospect_stage_tool_requires_explicit_recording_intent_and_owner_attestation():
    task = (
        "I confirm this owner-reported observation. Record the prospect stage: "
        "prospect reference prospect-001, stage qualified."
    )
    assert prospect_stage_record_matches_task(task)
    assert prospect_stage_owner_confirmation_matches_task(task, {
        "prospect_reference": "prospect-001",
        "stage": "qualified",
    })
    assert not prospect_stage_record_matches_task("Analyse the prospect stage.")
    assert not prospect_stage_record_matches_task("Do not record the prospect pipeline stage.")
    assert not prospect_stage_owner_confirmation_matches_task(
        task.replace("I confirm this owner-reported observation.", "The observation was mentioned."),
        {"prospect_reference": "prospect-001", "stage": "qualified"},
    )
    assert not prospect_stage_owner_confirmation_matches_task(
        task.replace("stage qualified", "stage proposal_sent"),
        {"prospect_reference": "prospect-001", "stage": "qualified"},
    )


def test_append_prospect_stage_event_is_idempotent_and_enforces_forward_progression():
    first_session = FakeSession([None, None])
    first, created = asyncio.run(append_prospect_stage_event(first_session, _product(), _payload()))
    assert created is True
    assert isinstance(first, WorkspaceProductProspectStageEvent)
    assert first.stage == "identified"
    assert first.owner_confirmed is True
    assert first.event_source == "owner_attestation"
    assert first_session.commits == 1

    duplicate_session = FakeSession([first])
    duplicate, created = asyncio.run(append_prospect_stage_event(
        duplicate_session, _product(), _payload()
    ))
    assert duplicate is first
    assert created is False
    assert duplicate_session.commits == 0

    qualified_payload = _payload(
        event_reference="event-prospect-001-qualified",
        stage="qualified",
        observed_at="2026-12-24T12:00:00+00:00",
        evidence_note="Owner-confirmed qualification evidence for the anonymised prospect record.",
    )
    qualified_session = FakeSession([None, first])
    qualified, created = asyncio.run(
        append_prospect_stage_event(qualified_session, _product(), qualified_payload)
    )
    assert created is True
    assert qualified.stage == "qualified"

    regression_session = FakeSession([None, qualified])
    with pytest.raises(ProspectPipelineError, match="cannot move backwards"):
        asyncio.run(append_prospect_stage_event(
            regression_session,
            _product(),
            _payload(
                event_reference="event-prospect-001-regression",
                stage="identified",
                observed_at="2026-12-24T13:00:00+00:00",
            ),
        ))
    assert regression_session.commits == 0


def test_append_prospect_stage_event_requires_first_identification_private_product_and_plan_channel():
    with pytest.raises(ProspectPipelineError, match="first be recorded"):
        asyncio.run(append_prospect_stage_event(
            FakeSession([None, None]),
            _product(),
            _payload(stage="qualified"),
        ))
    with pytest.raises(ProspectPipelineError, match="private workspace"):
        asyncio.run(append_prospect_stage_event(
            FakeSession(), _product(created_by_agent_id=None), _payload()
        ))
    with pytest.raises(ProspectPipelineError, match="not part"):
        asyncio.run(append_prospect_stage_event(
            FakeSession([None]),
            _product(),
            _payload(channel_id="paid_acquisition"),
        ))


def test_paid_pilot_acceptance_is_a_linked_terminal_prospect_event():
    proposal_sent = _event(
        id="proposal-sent-event",
        stage="proposal_sent",
        event_reference="event-prospect-001-proposal-sent",
        observed_at=datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc),
    )
    pilot = SimpleNamespace(
        id="pilot-accepted-1",
        prospect_reference="prospect-001",
        source_plan_id=PLAN_ID,
        source_channel_id="search_content",
        buyer_segment="Independent operations consultancies",
        accepted_at=datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc),
        evidence_note="Owner-confirmed accepted paid-pilot agreement and payment terms were reviewed.",
        evidence_url="https://evidence.example.org/accepted-pilot",
    )
    session = FakeSession([proposal_sent])
    event = asyncio.run(create_accepted_pilot_stage_event(session, _product(), pilot))
    assert event.stage == "paid_pilot_accepted"
    assert event.commercial_pilot_id == pilot.id
    assert event.prospect_reference == "prospect-001"
    assert event.owner_confirmed is True
    assert session.flushes == 1

    terminal_session = FakeSession([event])
    with pytest.raises(ProspectPipelineError, match="proposal_sent stage"):
        asyncio.run(create_accepted_pilot_stage_event(terminal_session, _product(), pilot))


def test_prospect_pipeline_summary_links_contracts_invoices_and_only_verified_cash():
    events = [
        _event(id="p1-identified", stage="identified", observed_at=datetime(2026, 12, 1, tzinfo=timezone.utc)),
        _event(id="p1-qualified", stage="qualified", observed_at=datetime(2026, 12, 2, tzinfo=timezone.utc)),
        _event(id="p1-demo", stage="demo_completed", observed_at=datetime(2026, 12, 3, tzinfo=timezone.utc)),
        _event(id="p1-proposal", stage="proposal_sent", observed_at=datetime(2026, 12, 4, tzinfo=timezone.utc)),
        _event(id="p1-accepted", stage="paid_pilot_accepted", commercial_pilot_id="pilot-1",
               observed_at=datetime(2026, 12, 5, tzinfo=timezone.utc)),
        _event(id="p2-identified", prospect_reference="prospect-002", channel_id="communities",
               stage="identified", observed_at=datetime(2026, 12, 1, tzinfo=timezone.utc)),
        _event(id="p2-lost", prospect_reference="prospect-002", channel_id="communities",
               stage="lost", observed_at=datetime(2026, 12, 3, tzinfo=timezone.utc)),
    ]
    pilots = [SimpleNamespace(
        id="pilot-1", product_id="product-prospect-1", prospect_reference="prospect-001",
        source_plan_id=PLAN_ID, source_channel_id="search_content",
        income_opportunity_id="income-1", amount=Decimal("1200.00"), currency="USD",
        accepted_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
    )]
    leads = [SimpleNamespace(
        id="income-1", status="in_progress", actual_income_verified=False,
        assessment={"invoice": {"status": "issued", "total_amount": "1200.00", "currency": "USD"}},
    )]
    ledger = [
        SimpleNamespace(
            income_opportunity_id="income-1", amount=Decimal("300.00"), currency="USD",
            status="received", signature_verified=True, actual_income_verified=True,
        ),
        SimpleNamespace(
            income_opportunity_id="income-1", amount=Decimal("900.00"), currency="USD",
            status="reversed", signature_verified=True, actual_income_verified=False,
        ),
        SimpleNamespace(
            income_opportunity_id="income-1", amount=Decimal("900.00"), currency="USD",
            status="pending", signature_verified=True, actual_income_verified=False,
        ),
    ]
    summary = summarize_product_prospect_pipeline(
        events, pilots, leads, ledger, plan_id=PLAN_ID
    )
    assert summary["prospect_record_count"] == 2
    assert summary["latest_prospects"][0]["prospect_reference"] == "prospect-001"
    assert summary["latest_prospects"][0]["latest_stage"] == "paid_pilot_accepted"
    assert summary["latest_prospects"][0]["channel_id"] == "search_content"
    assert summary["latest_prospects"][0]["event_count"] == 5
    assert summary["latest_prospects"][1]["prospect_reference"] == "prospect-002"
    assert summary["latest_prospects"][1]["latest_stage"] == "lost"
    assert summary["latest_stage_counts"]["paid_pilot_accepted"] == 1
    assert summary["latest_stage_counts"]["lost"] == 1
    assert summary["funnel_progression_counts"]["qualified"] == 1
    assert summary["funnel_progression_counts"]["proposal_sent"] == 1
    assert summary["paid_pilot_count"] == 1
    assert summary["contract_value_by_currency"] == {"USD": "1200.00"}
    assert summary["invoice_value_by_currency"] == {"USD": "1200.00"}
    assert summary["verified_received_cash_by_currency"] == {"USD": "300.00"}
    assert summary["accepted_paid_pilots"][0]["actual_income_verified"] is False
    assert summary["interpretation_guardrails"]["contract_value_is_not_received_cash"] is True




def test_prospect_pipeline_invoice_totals_exclude_drafts_and_approvals_and_use_invoice_currency():
    statuses = [
        ("prospect-draft", "draft", "90.00", "EUR"),
        ("prospect-approved", "approved_for_issuance", "180.00", "GBP"),
        ("prospect-issued", "issued", "270.00", "GBP"),
        ("prospect-partial", "partially_paid", "360.00", "EUR"),
        ("prospect-paid", "paid", "450.00", "USD"),
    ]
    events = []
    pilots = []
    leads = []
    for index, (reference, status, total, invoice_currency) in enumerate(statuses, start=1):
        pilot_id = f"pilot-{index}"
        income_id = f"income-{index}"
        events.append(_event(
            id=f"event-{index}",
            prospect_reference=reference,
            event_reference=f"event-{index}",
            stage="paid_pilot_accepted",
            commercial_pilot_id=pilot_id,
            observed_at=datetime(2026, 12, index, tzinfo=timezone.utc),
        ))
        # Contract denomination deliberately differs from invoice denomination
        # for some records to prove that each aggregate uses its own currency.
        pilots.append(SimpleNamespace(
            id=pilot_id,
            product_id="product-prospect-1",
            prospect_reference=reference,
            source_plan_id=PLAN_ID,
            source_channel_id="search_content",
            income_opportunity_id=income_id,
            amount=Decimal("1000.00"),
            currency="USD",
            accepted_at=datetime(2026, 12, index, tzinfo=timezone.utc),
        ))
        leads.append(SimpleNamespace(
            id=income_id,
            status="completed",
            actual_income_verified=False,
            assessment={"invoice": {
                "status": status,
                "total_amount": total,
                "currency": invoice_currency,
            }},
        ))

    summary = summarize_product_prospect_pipeline(
        events, pilots, leads, [], plan_id=PLAN_ID
    )
    assert summary["contract_value_by_currency"] == {"USD": "5000.00"}
    assert summary["invoice_value_by_currency"] == {
        "EUR": "360.00",
        "GBP": "270.00",
        "USD": "450.00",
    }
    assert summary["verified_received_cash_by_currency"] == {}
    by_reference = {
        item["prospect_reference"]: item
        for item in summary["accepted_paid_pilots"]
    }
    assert by_reference["prospect-draft"]["invoice_total_amount"] is None
    assert by_reference["prospect-approved"]["invoice_total_amount"] is None
    assert by_reference["prospect-issued"]["invoice_currency"] == "GBP"
    assert by_reference["prospect-partial"]["invoice_currency"] == "EUR"
    assert by_reference["prospect-paid"]["invoice_currency"] == "USD"
    assert summary["interpretation_guardrails"]["invoice_value_is_not_received_cash"] is True
    assert "drafts and approvals are excluded" in summary["interpretation_guardrails"]["invoice_value_basis"]



def test_prospect_pipeline_channel_economics_joins_latest_spend_with_attributed_contract_invoice_and_cash():
    events = [
        _event(
            id="search-accepted",
            prospect_reference="prospect-search",
            event_reference="search-accepted",
            channel_id="search_content",
            stage="paid_pilot_accepted",
            commercial_pilot_id="pilot-search",
            observed_at=datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
        ),
        _event(
            id="community-accepted",
            prospect_reference="prospect-community",
            event_reference="community-accepted",
            channel_id="communities",
            stage="paid_pilot_accepted",
            commercial_pilot_id="pilot-community",
            observed_at=datetime(2026, 12, 24, 11, 0, tzinfo=timezone.utc),
        ),
    ]
    pilots = [
        SimpleNamespace(
            id="pilot-search",
            product_id="product-prospect-1",
            prospect_reference="prospect-search",
            source_plan_id=PLAN_ID,
            source_channel_id="search_content",
            income_opportunity_id="income-search",
            amount=Decimal("1000.00"),
            currency="USD",
            accepted_at=datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id="pilot-community",
            product_id="product-prospect-1",
            prospect_reference="prospect-community",
            source_plan_id=PLAN_ID,
            source_channel_id="communities",
            income_opportunity_id="income-community",
            amount=Decimal("2000.00"),
            currency="USD",
            accepted_at=datetime(2026, 12, 24, 11, 0, tzinfo=timezone.utc),
        ),
    ]
    leads = [
        SimpleNamespace(
            id="income-search",
            status="completed",
            actual_income_verified=False,
            assessment={"invoice": {
                "status": "issued",
                "total_amount": "1000.00",
                "currency": "USD",
            }},
        ),
        SimpleNamespace(
            id="income-community",
            status="completed",
            actual_income_verified=False,
            assessment={"invoice": {
                "status": "draft",
                "total_amount": "2000.00",
                "currency": "USD",
            }},
        ),
    ]
    ledger = [
        SimpleNamespace(
            income_opportunity_id="income-search",
            amount=Decimal("250.00"),
            currency="USD",
            status="received",
            signature_verified=True,
            actual_income_verified=True,
        ),
        SimpleNamespace(
            income_opportunity_id="income-community",
            amount=Decimal("2000.00"),
            currency="USD",
            status="pending",
            signature_verified=True,
            actual_income_verified=False,
        ),
    ]
    snapshots = [
        SimpleNamespace(
            id="search-old",
            plan_id=PLAN_ID,
            channel_id="search_content",
            observed_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            impressions=500,
            visits=50,
            qualified_leads=5,
            trials=1,
            reported_sales=0,
            spend_amount=Decimal("50.00"),
            spend_currency="USD",
            owner_confirmed=True,
            event_source="owner_attestation",
        ),
        SimpleNamespace(
            id="search-latest",
            plan_id=PLAN_ID,
            channel_id="search_content",
            observed_at=datetime(2026, 12, 24, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 24, tzinfo=timezone.utc),
            impressions=2000,
            visits=300,
            qualified_leads=20,
            trials=8,
            reported_sales=2,
            spend_amount=Decimal("200.00"),
            spend_currency="USD",
            owner_confirmed=True,
            event_source="owner_attestation",
        ),
        SimpleNamespace(
            id="community-latest",
            plan_id=PLAN_ID,
            channel_id="communities",
            observed_at=datetime(2026, 12, 24, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 24, tzinfo=timezone.utc),
            impressions=400,
            visits=80,
            qualified_leads=8,
            trials=2,
            reported_sales=0,
            spend_amount=Decimal("40.00"),
            spend_currency="EUR",
            owner_confirmed=True,
            event_source="owner_attestation",
        ),
    ]
    summary = summarize_product_prospect_pipeline(
        events,
        pilots,
        leads,
        ledger,
        plan_id=PLAN_ID,
        channel_snapshots=snapshots,
        plan_channels={"search_content", "communities", "referrals"},
    )
    economics = {item["channel_id"]: item for item in summary["channel_economics"]}
    search = economics["search_content"]
    assert search["performance_snapshot"]["snapshot_id"] == "search-latest"
    assert search["performance_snapshot"]["cumulative_metrics"]["qualified_leads"] == 20
    assert search["performance_snapshot"]["owner_reported_spend"] == {
        "amount": "200.00",
        "currency": "USD",
        "cost_per_qualified_lead": "10.000000",
    }
    assert search["accepted_paid_pilot_count"] == 1
    assert search["contract_value_by_currency"] == {"USD": "1000.00"}
    assert search["invoice_value_by_currency"] == {"USD": "1000.00"}
    assert search["verified_received_cash_by_currency"] == {"USD": "250.00"}

    community = economics["communities"]
    assert community["performance_snapshot"]["owner_reported_spend"]["currency"] == "EUR"
    assert community["contract_value_by_currency"] == {"USD": "2000.00"}
    assert community["invoice_value_by_currency"] == {}
    assert community["verified_received_cash_by_currency"] == {}

    referrals = economics["referrals"]
    assert referrals["performance_snapshot"] is None
    assert referrals["prospect_record_count"] == 0
    assert summary["interpretation_guardrails"]["channel_comparison_is_profit_or_roi"] is False
    assert "periods may not align" in summary["interpretation_guardrails"]["channel_spend_basis"]


def test_prospect_pipeline_marks_bounded_results_as_partial():
    summary = summarize_product_prospect_pipeline(
        [_event()], [], [], [], plan_id=PLAN_ID, has_more_events=True
    )
    assert summary["summary_status"] == "partial"
    assert summary["has_more_events"] is True


def test_prospect_pipeline_migration_adds_link_fields_indexes_and_append_only_history(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1] / "alembic" / "versions"
        / "0070_product_prospect_pipeline.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0070_product_prospect_pipeline", migration_path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    Table("workspace_products", metadata, Column("id", String(36), primary_key=True))
    Table("workspace_product_commercial_pilots", metadata, Column("id", String(36), primary_key=True), Column("product_id", String(36), nullable=False))
    try:
        metadata.create_all(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
            migration.upgrade()
            columns = {
                item["name"]: item
                for item in inspect(connection).get_columns("workspace_product_commercial_pilots")
            }
            assert columns["prospect_reference"]["nullable"] is True
            assert columns["source_plan_id"]["nullable"] is True
            assert columns["source_channel_id"]["nullable"] is True
            assert "uq_product_commercial_pilot_prospect_reference" in {
                item["name"] for item in inspect(connection).get_indexes("workspace_product_commercial_pilots")
            }
            event_columns = {
                item["name"]: item
                for item in inspect(connection).get_columns("workspace_product_prospect_stage_events")
            }
            assert event_columns["owner_confirmed"]["nullable"] is False
            assert "ix_product_prospect_history" in {
                item["name"] for item in inspect(connection).get_indexes("workspace_product_prospect_stage_events")
            }
            assert "ix_product_prospect_channel_stage" in {
                item["name"] for item in inspect(connection).get_indexes("workspace_product_prospect_stage_events")
            }
            foreign_keys = inspect(connection).get_foreign_keys("workspace_product_prospect_stage_events")
            assert {item["referred_table"] for item in foreign_keys} == {
                "workspace_products", "workspace_product_commercial_pilots",
            }
            constraints = inspect(connection).get_check_constraints("workspace_product_prospect_stage_events")
            assert len(constraints) >= 6
            unique_constraints = {
                item["name"] for item in inspect(connection).get_unique_constraints("workspace_product_prospect_stage_events")
            }
            assert "uq_product_prospect_stage_pilot_link" in unique_constraints
            migration.downgrade()
            assert "workspace_product_prospect_stage_events" not in inspect(connection).get_table_names()
            remaining = {
                item["name"] for item in inspect(connection).get_columns("workspace_product_commercial_pilots")
            }
            assert not {"prospect_reference", "source_plan_id", "source_channel_id"} & remaining
    finally:
        engine.dispose()


def test_prospect_terminal_stages_cannot_be_reopened_or_advanced():
    from app.prospect_pipeline import _validate_progression

    accepted = _event(stage="paid_pilot_accepted", commercial_pilot_id="pilot-1")
    lost = _event(stage="lost")
    for latest in (accepted, lost):
        with pytest.raises(ProspectPipelineError, match="terminal stage"):
            _validate_progression(
                latest,
                plan_id=PLAN_ID,
                channel_id="search_content",
                buyer_segment="Independent operations consultancies",
                stage="qualified",
                observed_at=datetime(2026, 12, 24, 17, 0, tzinfo=timezone.utc),
            )

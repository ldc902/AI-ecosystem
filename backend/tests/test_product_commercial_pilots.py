import asyncio
import importlib.util
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from sqlalchemy import Column, MetaData, String, Table, create_engine, inspect

from app import main
from app.models import IncomeOpportunityLead, WorkspaceProductCommercialPilot
from app.schemas import WorkspaceProductCommercialPilotIn


class FakeSession:
    def __init__(self, product=None):
        self.product = product
        self.pilots = {}
        self.leads = {}
        self.added = []
        self.commits = 0
        self.refreshed = None
        self.rolled_back = False

    async def get(self, model, key, **kwargs):
        if model is main.WorkspaceProduct:
            return self.product if self.product and self.product.id == key else None
        if model is WorkspaceProductCommercialPilot:
            return self.pilots.get(key)
        if model is IncomeOpportunityLead:
            return self.leads.get(key)
        raise AssertionError(f"Unexpected model lookup: {model}")

    def add(self, value):
        self.added.append(value)
        if isinstance(value, WorkspaceProductCommercialPilot):
            self.pilots[value.id] = value
        elif isinstance(value, IncomeOpportunityLead):
            self.leads[value.id] = value
        else:
            raise AssertionError(f"Unexpected model insertion: {type(value)}")

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rolled_back = True

    async def refresh(self, value):
        self.refreshed = value
        if getattr(value, "recorded_at", None) is None:
            value.recorded_at = datetime.now(timezone.utc)


def _product(**overrides):
    fields = {"id": "product-private-1", "created_by_agent_id": "agent-1", "name": "Operations reporting prototype"}
    fields.update(overrides)
    return SimpleNamespace(**fields)


def _payload(**overrides):
    values = {
        "agreement_reference": "PILOT-2026-001",
        "title": "Reporting workflow pilot",
        "buyer_segment": "Independent operations consultancies",
        "scope_of_work": (
            "Configure the reporting prototype for one pilot workflow, deliver the agreed "
            "automation and provide a handover guide."
        ),
        "amount": Decimal("750.00"),
        "currency": "usd",
        "payment_terms": "50 percent deposit and the remainder after accepted handoff.",
        "milestones": ["Configure pilot workflow", "Deliver and hand over the pilot"],
        "accepted_at": datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc),
        "evidence_note": (
            "Owner reviewed the signed pilot agreement and the buyer's written acceptance "
            "of the described scope and payment terms."
        ),
        "evidence_url": "https://evidence.example.org/pilot-acceptance",
        "owner_confirmed": True,
    }
    values.update(overrides)
    return WorkspaceProductCommercialPilotIn(**values)


def test_commercial_pilot_schema_requires_positive_amount_timezone_and_safe_evidence():
    with pytest.raises(ValueError):
        _payload(amount=Decimal("0"))
    with pytest.raises(ValueError, match="timezone"):
        _payload(accepted_at="2026-12-23T10:00:00")
    assert _payload().currency == "USD"
    for url in (
        "http://evidence.example.org/agreement",
        "https://user:pass@evidence.example.org/agreement",
        "https://evidence.example.org/agreement?token=secret",
        "https://evidence.example.org/agreement#section",
        "https://localhost/agreement",
        "https://127.0.0.1/agreement",
        "https://192.168.1.5/agreement",
    ):
        with pytest.raises(ValueError):
            _payload(evidence_url=url)
    with pytest.raises(ValueError, match="anonymised"):
        _payload(buyer_segment="Alex Person alex@example.org")


def test_accepted_paid_pilot_creates_delivery_ready_income_workflow_without_cash():
    session = FakeSession(_product())
    pilot = asyncio.run(
        main.record_workspace_product_commercial_pilot(session.product.id, _payload(), session)
    )
    assert isinstance(pilot, WorkspaceProductCommercialPilot)
    assert pilot.owner_confirmed is True
    assert pilot.event_source == "owner_attestation"
    assert pilot.currency == "USD"
    assert pilot.amount == Decimal("750.00")
    assert pilot.income_opportunity_id in session.leads
    assert session.commits == 1

    lead = session.leads[pilot.income_opportunity_id]
    assert lead.status == "accepted"
    assert lead.category == "product_pilot"
    assert lead.actual_income_verified is False
    assert lead.gross_payout == Decimal("750.00")
    assert lead.estimated_hours is None
    assert lead.economics_complete is False
    assert lead.source_url == ""
    assert lead.assessment["commercial_origin"] == "private_workspace_product"
    assert lead.assessment["actual_income_verified"] is False
    assert lead.assessment["client_response"]["response"] == "accepted"
    assert lead.assessment["client_response"]["acceptance_type"] == "already_accepted_paid_pilot"
    preparation = lead.assessment["preparation"]
    assert preparation["draft_hash"] == main._income_opportunity_preparation_hash(preparation)
    assert preparation["milestones"] == _payload().milestones

    started = asyncio.run(main.start_income_opportunity_delivery(
        lead.id,
        main.IncomeOpportunityDeliveryStartIn(
            attempt_id=preparation["submission_attempt"]["attempt_id"],
            owner_confirmed=True,
            evidence_note="Owner confirmed delivery can start against the accepted pilot agreement.",
        ),
        session,
    ))
    assert started.status == "in_progress"
    assert started.actual_income_verified is False
    assert started.assessment["delivery"]["status"] == "in_progress"
    assert session.commits == 2


def test_commercial_pilot_reference_is_idempotent_and_terms_cannot_be_rewritten():
    session = FakeSession(_product())
    first = asyncio.run(main.record_workspace_product_commercial_pilot(session.product.id, _payload(), session))
    second = asyncio.run(main.record_workspace_product_commercial_pilot(
        session.product.id, _payload(agreement_reference="pilot-2026-001"), session
    ))
    assert second.id == first.id
    assert len(session.leads) == 1
    assert len(session.pilots) == 1
    assert session.commits == 1

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.record_workspace_product_commercial_pilot(
            session.product.id, _payload(amount=Decimal("800.00")), session
        ))
    assert error.value.status_code == 409
    assert session.commits == 1


def test_commercial_pilot_requires_private_product_and_owner_confirmation():
    with pytest.raises(HTTPException) as private_error:
        asyncio.run(main.record_workspace_product_commercial_pilot(
            "product-public", _payload(), FakeSession(_product(id="product-public", created_by_agent_id=None))
        ))
    assert private_error.value.status_code == 409
    session = FakeSession(_product())
    with pytest.raises(HTTPException) as approval_error:
        asyncio.run(main.record_workspace_product_commercial_pilot(
            session.product.id, _payload(owner_confirmed=False), session
        ))
    assert approval_error.value.status_code == 422
    assert session.added == []
    assert session.commits == 0


def test_commercial_pilot_rejects_missing_product():
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.record_workspace_product_commercial_pilot(
            "missing-product", _payload(), FakeSession(None)
        ))
    assert error.value.status_code == 404


def test_commercial_pilot_migration_creates_linked_table_and_indexes(monkeypatch):
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic" / "versions" / "0068_workspace_product_commercial_pilots.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0068_workspace_product_commercial_pilots", migration_path)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")
    metadata = MetaData()
    Table("workspace_products", metadata, Column("id", String(36), primary_key=True))
    Table("income_opportunity_leads", metadata, Column("id", String(64), primary_key=True))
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
            assert columns["amount"]["nullable"] is False
            assert columns["owner_confirmed"]["nullable"] is False
            assert "ix_product_commercial_pilots_product_accepted" in {
                item["name"] for item in inspect(connection).get_indexes("workspace_product_commercial_pilots")
            }
            fks = inspect(connection).get_foreign_keys("workspace_product_commercial_pilots")
            assert {item["referred_table"] for item in fks} == {"workspace_products", "income_opportunity_leads"}
            assert len(inspect(connection).get_unique_constraints("workspace_product_commercial_pilots")) == 2
            migration.downgrade()
            assert "workspace_product_commercial_pilots" not in inspect(connection).get_table_names()
    finally:
        engine.dispose()


def test_accepted_pilot_links_terminal_prospect_stage_only_after_proposal_sent():
    from app.models import WorkspaceProductProspectStageEvent

    proposal = SimpleNamespace(
        id="proposal-sent-001",
        product_id="product-private-1",
        plan_id="a1b2c3d4e5f60718",
        prospect_reference="prospect-001",
        channel_id="search_content",
        stage="proposal_sent",
        buyer_segment="Independent operations consultancies",
        observed_at=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )

    class ProspectLinkedPilotSession(FakeSession):
        def __init__(self, product, latest):
            super().__init__(product)
            self.latest = latest
            self.prospect_events = []
            self.flushes = 0

        async def scalar(self, statement):
            return self.latest

        async def flush(self):
            self.flushes += 1

        def add(self, value):
            if isinstance(value, WorkspaceProductProspectStageEvent):
                self.prospect_events.append(value)
            else:
                super().add(value)

    values = {
        "prospect_reference": "prospect-001",
        "source_plan_id": "a1b2c3d4e5f60718",
        "source_channel_id": "search_content",
    }
    session = ProspectLinkedPilotSession(_product(), proposal)
    pilot = asyncio.run(main.record_workspace_product_commercial_pilot(
        session.product.id, _payload(**values, accepted_at=datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)), session
    ))
    assert pilot.prospect_reference == "prospect-001"
    assert pilot.source_plan_id == "a1b2c3d4e5f60718"
    assert pilot.source_channel_id == "search_content"
    assert len(session.prospect_events) == 1
    event = session.prospect_events[0]
    assert event.stage == "paid_pilot_accepted"
    assert event.commercial_pilot_id == pilot.id
    assert event.prospect_reference == pilot.prospect_reference
    assert event.owner_confirmed is True
    assert session.flushes == 1
    assert session.commits == 1

    not_sent = SimpleNamespace(**{**proposal.__dict__, "stage": "qualified"})
    blocked_session = ProspectLinkedPilotSession(_product(), not_sent)
    with pytest.raises(HTTPException) as blocked:
        asyncio.run(main.record_workspace_product_commercial_pilot(
            blocked_session.product.id, _payload(**values), blocked_session
        ))
    assert blocked.value.status_code == 409
    assert blocked_session.commits == 0
    assert blocked_session.rolled_back is True

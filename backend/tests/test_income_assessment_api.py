import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import main
from app.schemas import IncomeOpportunityAssessmentIn


class FakeSession:
    def __init__(self, lead):
        self.lead = lead
        self.commits = 0
        self.refreshed = None

    async def get(self, model, key):
        assert model is main.IncomeOpportunityLead
        return self.lead if self.lead and self.lead.id == key else None

    async def commit(self):
        self.commits += 1

    async def refresh(self, value):
        self.refreshed = value


def _lead(**overrides):
    fields = {
        "id": "a" * 64,
        "name": "Remote paid research",
        "category": "research_and_data",
        "status": "discovered",
        "gross_payout": None,
        "payout_currency": None,
        "estimated_hours": None,
        "economics_complete": False,
        "assessment": None,
        "assessment_evidence": None,
        "assessed_at": None,
        "actual_income_verified": False,
    }
    fields.update(overrides)
    return SimpleNamespace(**fields)


def _payload(**overrides):
    values = {
        "payout_currency": "USD",
        "gross_payout": 300,
        "estimated_hours": 10,
        "direct_cost": 15,
        "platform_fees": 15,
        "success_probability": 0.8,
        "payment_reliability": 0.9,
        "execution_feasibility": 0.75,
        "downside_risk": 0.2,
        "lawful": True,
        "platform_compliant": True,
        "source_verified": True,
        "evidence_note": "Verified the original listing's payout, fees, hours and payment terms.",
    }
    values.update(overrides)
    return IncomeOpportunityAssessmentIn(**values)


def test_assess_income_opportunity_persists_score_without_marking_cash_received():
    lead = _lead()
    session = FakeSession(lead)

    result = asyncio.run(main.assess_income_opportunity(lead.id, _payload(), session))

    assert result is lead
    assert lead.status == "assessed"
    assert lead.assessment["assessment_status"] == "scored"
    assert lead.assessment["score"]["risk_adjusted_net_estimate"] == 151.2
    assert lead.gross_payout == 300
    assert lead.payout_currency == "USD"
    assert lead.estimated_hours == 10
    assert lead.economics_complete is True
    assert lead.assessment_evidence.startswith("Verified the original listing")
    assert lead.assessed_at is not None
    assert lead.actual_income_verified is False
    assert lead.assessment["actual_income_verified"] is False
    session.commits == 1
    assert session.refreshed is lead


def test_assess_income_opportunity_persists_incomplete_unknowns_without_score():
    lead = _lead()
    session = FakeSession(lead)
    payload = _payload(
        gross_payout=None,
        payout_currency=None,
        direct_cost=None,
        platform_fees=None,
        success_probability=None,
        payment_reliability=None,
        execution_feasibility=None,
        downside_risk=None,
        lawful=None,
        platform_compliant=None,
    )

    asyncio.run(main.assess_income_opportunity(lead.id, payload, session))

    assert lead.status == "assessed"
    assert lead.assessment["assessment_status"] == "incomplete"
    assert lead.assessment["score"] is None
    assert "gross_payout" in lead.assessment["missing_fields"]
    assert "payment_reliability" in lead.assessment["missing_fields"]
    assert lead.gross_payout is None
    assert lead.economics_complete is False
    assert lead.actual_income_verified is False


def test_assess_income_opportunity_requires_explicit_source_confirmation():
    lead = _lead()
    session = FakeSession(lead)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.assess_income_opportunity(
            lead.id,
            _payload(source_verified=False),
            session,
        ))

    assert error.value.status_code == 422
    assert "checked against the original source" in error.value.detail
    assert lead.assessment is None
    assert session.commits == 0


def test_assess_income_opportunity_rejects_lifecycle_states_past_assessment():
    lead = _lead(status="accepted")
    session = FakeSession(lead)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.assess_income_opportunity(lead.id, _payload(), session))

    assert error.value.status_code == 409
    assert session.commits == 0


def test_assess_income_opportunity_returns_not_found_for_unknown_lead():
    session = FakeSession(None)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.assess_income_opportunity("missing", _payload(), session))

    assert error.value.status_code == 404
    assert session.commits == 0



def _scored_eligible_assessment():
    return {
        "version": 1,
        "assessment_status": "scored",
        "missing_fields": [],
        "inputs": {"source_verified": True},
        "score": {
            "eligible_for_consideration": True,
            "risk_adjusted_net_estimate": 151.2,
        },
        "actual_income_verified": False,
        "score_is_not_authorization": True,
    }


def test_qualify_income_opportunity_requires_owner_confirmation_and_records_audit():
    lead = _lead(status="assessed", assessment=_scored_eligible_assessment())
    session = FakeSession(lead)
    payload = main.IncomeOpportunityQualificationIn(
        owner_confirmed=True,
        evidence_note="Checked original eligibility, payout country, withdrawal method and closing date.",
    )

    result = asyncio.run(main.qualify_income_opportunity(lead.id, payload, session))

    assert result is lead
    assert lead.status == "eligible"
    assert lead.assessment["qualification"]["owner_confirmed"] is True
    assert lead.assessment["qualification"]["evidence_note"].startswith("Checked original")
    assert lead.assessment["qualification"]["qualified_at"]
    assert lead.assessment["actual_income_verified"] is False
    assert lead.actual_income_verified is False
    assert session.commits == 1
    assert session.refreshed is lead


def test_qualify_income_opportunity_rejects_ineligible_score():
    assessment = _scored_eligible_assessment()
    assessment["score"]["eligible_for_consideration"] = False
    lead = _lead(status="assessed", assessment=assessment)
    session = FakeSession(lead)
    payload = main.IncomeOpportunityQualificationIn(
        owner_confirmed=True,
        evidence_note="Checked source eligibility, payout country and payment method.",
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.qualify_income_opportunity(lead.id, payload, session))

    assert error.value.status_code == 409
    assert session.commits == 0
    assert lead.status == "assessed"


def test_qualify_income_opportunity_rejects_incomplete_assessment():
    lead = _lead(
        status="assessed",
        assessment={
            "assessment_status": "incomplete",
            "score": None,
            "actual_income_verified": False,
        },
    )
    session = FakeSession(lead)
    payload = main.IncomeOpportunityQualificationIn(
        owner_confirmed=True,
        evidence_note="Checked source eligibility, payout country and payment method.",
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.qualify_income_opportunity(lead.id, payload, session))

    assert error.value.status_code == 409
    assert session.commits == 0


def test_qualify_income_opportunity_rejects_without_owner_confirmation():
    lead = _lead(status="assessed", assessment=_scored_eligible_assessment())
    session = FakeSession(lead)
    payload = main.IncomeOpportunityQualificationIn(
        owner_confirmed=False,
        evidence_note="Checked source eligibility, payout country and payment method.",
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.qualify_income_opportunity(lead.id, payload, session))

    assert error.value.status_code == 422
    assert session.commits == 0


def test_qualify_income_opportunity_rejects_invalid_lifecycle_and_missing_leads():
    payload = main.IncomeOpportunityQualificationIn(
        owner_confirmed=True,
        evidence_note="Checked source eligibility, payout country and payment method.",
    )
    wrong_state = _lead(status="accepted", assessment=_scored_eligible_assessment())
    with pytest.raises(HTTPException) as wrong_state_error:
        asyncio.run(main.qualify_income_opportunity(wrong_state.id, payload, FakeSession(wrong_state)))
    assert wrong_state_error.value.status_code == 409

    with pytest.raises(HTTPException) as missing_error:
        asyncio.run(main.qualify_income_opportunity("missing", payload, FakeSession(None)))
    assert missing_error.value.status_code == 404


def test_qualify_income_opportunity_rejects_score_without_source_verification():
    assessment = _scored_eligible_assessment()
    assessment["inputs"]["source_verified"] = False
    lead = _lead(status="assessed", assessment=assessment)
    session = FakeSession(lead)
    payload = main.IncomeOpportunityQualificationIn(
        owner_confirmed=True,
        evidence_note="Checked source eligibility, payout country and payment method.",
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.qualify_income_opportunity(lead.id, payload, session))

    assert error.value.status_code == 409
    assert session.commits == 0
    assert lead.status == "assessed"

import asyncio
from types import SimpleNamespace
from datetime import datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException

from app import main
from app.schemas import IncomeOpportunityAssessmentIn


class FakeSession:
    def __init__(self, lead):
        self.lead = lead
        self.commits = 0
        self.refreshed = None

    async def get(self, model, key, **kwargs):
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



def _qualified_assessment():
    assessment = _scored_eligible_assessment()
    assessment["inputs"] = {"source_verified": True}
    assessment["qualification"] = {
        "owner_confirmed": True,
        "evidence_note": "Owner verified eligibility and payout access against the source.",
        "qualified_at": "2026-12-20T00:00:00+00:00",
    }
    return assessment


def _preparation_payload(**overrides):
    values = {
        "destination_url": "https://example.com/apply/remote-research",
        "recipient_name": "Hiring team",
        "subject": "Research analysis support proposal",
        "proposed_compensation": "USD 500 fixed price",
        "payment_terms": "50% after kickoff and 50% after accepted final delivery within seven days.",
        "opening": "I reviewed your project brief and can support the requested research workflow.",
        "proposal_body": (
            "I will deliver a documented research dataset, a quality-checked analysis, "
            "and a concise findings report. I will validate source quality, record methodology, "
            "and flag any uncertainty rather than filling evidence gaps with assumptions."
        ),
        "delivery_plan": (
            "First I will confirm scope and acceptance criteria, then produce a sample, "
            "complete the agreed research, and deliver the final files for review."
        ),
        "milestones": ["Scope confirmation", "Sample delivery", "Final handoff"],
        "risks_and_assumptions": (
            "The proposed schedule assumes timely access to source materials and written "
            "acceptance criteria. No exclusivity or unpaid extended trial is assumed."
        ),
    }
    values.update(overrides)
    return main.IncomeOpportunityPreparationIn(**values)


def test_preparation_requires_explicit_compensation_and_payment_terms():
    payload = _preparation_payload(
        proposed_compensation=" USD 500 fixed price ",
        payment_terms=" 50% after kickoff and 50% after accepted delivery. ",
    )
    assert payload.proposed_compensation == "USD 500 fixed price"
    assert payload.payment_terms == "50% after kickoff and 50% after accepted delivery."

    with pytest.raises(ValueError):
        _preparation_payload(proposed_compensation=" ")
    with pytest.raises(ValueError):
        _preparation_payload(payment_terms="Pay later")


def test_changing_compensation_invalidates_the_proposal_fingerprint():
    lead = _lead(status="eligible", assessment=_qualified_assessment())
    session = FakeSession(lead)
    first = _preparation_payload()
    asyncio.run(main.prepare_income_opportunity(lead.id, first, session))
    first_hash = lead.assessment["preparation"]["draft_hash"]

    revised = _preparation_payload(proposed_compensation="USD 650 fixed price")
    asyncio.run(main.prepare_income_opportunity(lead.id, revised, session))

    preparation = lead.assessment["preparation"]
    assert preparation["proposed_compensation"] == "USD 650 fixed price"
    assert preparation["draft_hash"] != first_hash
    assert preparation["draft_hash"] == main._income_opportunity_preparation_hash(preparation)


def test_prepare_income_opportunity_saves_hash_bound_draft_and_transitions_status():
    lead = _lead(status="eligible", assessment=_qualified_assessment())
    session = FakeSession(lead)
    payload = _preparation_payload()

    result = asyncio.run(main.prepare_income_opportunity(lead.id, payload, session))

    preparation = lead.assessment["preparation"]
    assert result is lead
    assert lead.status == "prepared"
    assert preparation["destination_url"] == payload.destination_url
    assert preparation["proposal_body"] == payload.proposal_body
    assert len(preparation["draft_hash"]) == 64
    assert preparation["draft_hash"] == main._income_opportunity_preparation_hash(preparation)
    assert preparation["approval"] is None
    assert lead.actual_income_verified is False
    assert session.commits == 1


def test_prepare_income_opportunity_requires_owner_qualified_eligible_assessment():
    lead = _lead(status="eligible", assessment=_scored_eligible_assessment())
    session = FakeSession(lead)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.prepare_income_opportunity(lead.id, _preparation_payload(), session))

    assert error.value.status_code == 409
    assert session.commits == 0
    assert lead.status == "eligible"


def test_preparation_schema_rejects_local_destination():
    with pytest.raises(ValueError):
        _preparation_payload(destination_url="http://127.0.0.1/admin")


def test_approve_preparation_binds_approval_to_exact_hash_and_destination():
    lead = _lead(status="prepared", assessment=_qualified_assessment())
    session = FakeSession(lead)
    payload = _preparation_payload()
    asyncio.run(main.prepare_income_opportunity(lead.id, payload, session))
    preparation = lead.assessment["preparation"]
    approval_payload = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash=preparation["draft_hash"],
        owner_confirmed=True,
        evidence_note="Reviewed the exact proposal text, named recipient and destination URL.",
    )

    result = asyncio.run(
        main.approve_income_opportunity_preparation(lead.id, approval_payload, session)
    )

    approval = lead.assessment["preparation"]["approval"]
    assert result is lead
    assert approval["status"] == "approved_for_submission"
    assert approval["draft_hash"] == preparation["draft_hash"]
    assert approval["destination_url"] == payload.destination_url
    assert approval["submission_performed"] is False
    assert lead.status == "prepared"
    assert lead.actual_income_verified is False


def test_approve_preparation_rejects_stale_hash_and_missing_owner_confirmation():
    lead = _lead(status="prepared", assessment=_qualified_assessment())
    session = FakeSession(lead)
    asyncio.run(main.prepare_income_opportunity(lead.id, _preparation_payload(), session))

    stale = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash="0" * 64,
        owner_confirmed=True,
        evidence_note="Reviewed the exact proposal text and destination.",
    )
    with pytest.raises(HTTPException) as stale_error:
        asyncio.run(main.approve_income_opportunity_preparation(lead.id, stale, session))
    assert stale_error.value.status_code == 409

    current_hash = lead.assessment["preparation"]["draft_hash"]
    unconfirmed = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash=current_hash,
        owner_confirmed=False,
        evidence_note="Reviewed the exact proposal text and destination.",
    )
    with pytest.raises(HTTPException) as confirmation_error:
        asyncio.run(main.approve_income_opportunity_preparation(lead.id, unconfirmed, session))
    assert confirmation_error.value.status_code == 422
    assert session.commits == 1  # only the initial draft save


def test_editing_preparation_invalidates_previous_approval():
    lead = _lead(status="prepared", assessment=_qualified_assessment())
    session = FakeSession(lead)
    initial = _preparation_payload()
    asyncio.run(main.prepare_income_opportunity(lead.id, initial, session))
    old_hash = lead.assessment["preparation"]["draft_hash"]
    approval = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash=old_hash,
        owner_confirmed=True,
        evidence_note="Reviewed the exact proposal text and destination.",
    )
    asyncio.run(main.approve_income_opportunity_preparation(lead.id, approval, session))
    assert lead.assessment["preparation"]["approval"]["status"] == "approved_for_submission"

    revised = _preparation_payload(
        proposal_body=(
            "I will deliver a revised, source-audited research dataset, a checked analysis, "
            "and a clear findings report. I will document each source, record methodology, "
            "and state all material limitations openly."
        )
    )
    asyncio.run(main.prepare_income_opportunity(lead.id, revised, session))

    preparation = lead.assessment["preparation"]
    assert preparation["draft_hash"] != old_hash
    assert preparation["approval"] is None
    assert lead.status == "prepared"
    assert lead.actual_income_verified is False


def test_changing_preparation_destination_invalidates_previous_approval():
    lead = _lead(status="prepared", assessment=_qualified_assessment())
    session = FakeSession(lead)
    initial = _preparation_payload()
    asyncio.run(main.prepare_income_opportunity(lead.id, initial, session))
    old_hash = lead.assessment["preparation"]["draft_hash"]
    approval = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash=old_hash,
        owner_confirmed=True,
        evidence_note="Reviewed the exact proposal content and original application destination.",
    )
    asyncio.run(main.approve_income_opportunity_preparation(lead.id, approval, session))

    revised = _preparation_payload(destination_url="https://example.org/alternate-application")
    asyncio.run(main.prepare_income_opportunity(lead.id, revised, session))

    preparation = lead.assessment["preparation"]
    assert preparation["destination_url"] == revised.destination_url
    assert preparation["draft_hash"] != old_hash
    assert preparation["approval"] is None
    assert preparation["approval"] != approval.model_dump()


def _prepared_and_approved():
    lead = _lead(status="eligible", assessment=_qualified_assessment())
    session = FakeSession(lead)
    draft = _preparation_payload()
    asyncio.run(main.prepare_income_opportunity(lead.id, draft, session))
    approval = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash=lead.assessment["preparation"]["draft_hash"],
        owner_confirmed=True,
        evidence_note="Reviewed the exact proposal text, recipient and destination URL.",
    )
    asyncio.run(main.approve_income_opportunity_preparation(lead.id, approval, session))
    return lead, session, draft


def _start_submission_payload(lead, **overrides):
    values = {
        "draft_hash": lead.assessment["preparation"]["draft_hash"],
        "owner_confirmed": True,
        "evidence_note": "Reviewed the approved draft and am opening its exact destination for manual submission.",
    }
    values.update(overrides)
    return main.IncomeOpportunitySubmissionStartIn(**values)


def _submission_result_payload(attempt, outcome, **overrides):
    values = {
        "attempt_id": attempt["attempt_id"],
        "outcome": outcome,
        "owner_confirmed": True,
        "evidence_note": "I checked the destination and can confirm the recorded submission outcome.",
    }
    values.update(overrides)
    return main.IncomeOpportunitySubmissionResultIn(**values)


def test_start_submission_consumes_exact_approval_once_without_external_write():
    lead, session, _ = _prepared_and_approved()
    payload = _start_submission_payload(lead)

    result = asyncio.run(main.start_income_opportunity_submission(lead.id, payload, session))

    preparation = lead.assessment["preparation"]
    attempt = preparation["submission_attempt"]
    assert result is lead
    assert lead.status == "prepared"
    assert preparation["approval"]["status"] == "consumed_for_handoff"
    assert preparation["approval"]["attempt_id"] == attempt["attempt_id"]
    assert attempt["status"] == "ready_for_manual_submission"
    assert attempt["external_submission_performed"] is False
    assert lead.actual_income_verified is False
    assert session.commits == 3

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.start_income_opportunity_submission(lead.id, payload, session))
    assert error.value.status_code == 409
    assert session.commits == 3


def test_start_submission_rejects_hash_mismatch_and_requires_approval():
    lead, session, _ = _prepared_and_approved()
    stale = _start_submission_payload(lead, draft_hash="0" * 64)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.start_income_opportunity_submission(lead.id, stale, session))

    assert error.value.status_code == 409
    assert session.commits == 2
    assert lead.assessment["preparation"]["approval"]["status"] == "approved_for_submission"


def test_owner_reported_submission_advances_to_applied_but_not_verified_cash():
    lead, session, _ = _prepared_and_approved()
    asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    ))
    attempt = lead.assessment["preparation"]["submission_attempt"]

    result = asyncio.run(main.record_income_opportunity_submission_result(
        lead.id,
        _submission_result_payload(attempt, "submitted"),
        session,
    ))

    final_attempt = lead.assessment["preparation"]["submission_attempt"]
    assert result is lead
    assert lead.status == "applied"
    assert final_attempt["status"] == "owner_reported_submitted"
    assert final_attempt["outcome_source"] == "owner_attestation"
    assert final_attempt["external_submission_performed"] is True
    assert lead.actual_income_verified is False
    assert lead.assessment["actual_income_verified"] is False


def test_not_submitted_outcome_allows_new_approval_but_requires_new_handoff():
    lead, session, _ = _prepared_and_approved()
    asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    ))
    first_attempt = lead.assessment["preparation"]["submission_attempt"]
    asyncio.run(main.record_income_opportunity_submission_result(
        lead.id,
        _submission_result_payload(first_attempt, "not_submitted"),
        session,
    ))

    reapproval = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash=lead.assessment["preparation"]["draft_hash"],
        owner_confirmed=True,
        evidence_note="Rechecked the same draft and destination before authorizing a new attempt.",
    )
    asyncio.run(main.approve_income_opportunity_preparation(lead.id, reapproval, session))
    second_attempt = asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    )).assessment["preparation"]["submission_attempt"]

    assert second_attempt["attempt_id"] != first_attempt["attempt_id"]
    assert len(lead.assessment["preparation"]["submission_attempts"]) == 2
    assert lead.assessment["preparation"]["approval"]["status"] == "consumed_for_handoff"
    assert lead.status == "prepared"


def test_uncertain_submission_outcome_blocks_retry_until_owner_resolves_it():
    lead, session, _ = _prepared_and_approved()
    asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    ))
    attempt = lead.assessment["preparation"]["submission_attempt"]
    asyncio.run(main.record_income_opportunity_submission_result(
        lead.id,
        _submission_result_payload(attempt, "outcome_unknown"),
        session,
    ))

    with pytest.raises(HTTPException) as start_error:
        asyncio.run(main.start_income_opportunity_submission(
            lead.id,
            _start_submission_payload(lead),
            session,
        ))
    assert start_error.value.status_code == 409

    unresolved = lead.assessment["preparation"]["submission_attempt"]
    asyncio.run(main.record_income_opportunity_submission_result(
        lead.id,
        _submission_result_payload(unresolved, "not_submitted"),
        session,
    ))
    assert lead.assessment["preparation"]["submission_attempt"]["status"] == "owner_reported_not_submitted"
    assert lead.status == "prepared"


def test_submission_result_requires_matching_attempt_and_owner_confirmation():
    lead, session, _ = _prepared_and_approved()
    asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    ))
    attempt = lead.assessment["preparation"]["submission_attempt"]

    mismatch = _submission_result_payload(attempt, "submitted", attempt_id="00000000-0000-0000-0000-000000000000")
    with pytest.raises(HTTPException) as mismatch_error:
        asyncio.run(main.record_income_opportunity_submission_result(lead.id, mismatch, session))
    assert mismatch_error.value.status_code == 409

    unconfirmed = _submission_result_payload(attempt, "submitted", owner_confirmed=False)
    with pytest.raises(HTTPException) as confirmation_error:
        asyncio.run(main.record_income_opportunity_submission_result(lead.id, unconfirmed, session))
    assert confirmation_error.value.status_code == 422
    assert lead.status == "prepared"
    assert lead.actual_income_verified is False


def test_active_submission_handoff_locks_draft_from_revision():
    lead, session, draft = _prepared_and_approved()
    asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    ))
    commits_before_edit = session.commits

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.prepare_income_opportunity(lead.id, draft, session))

    assert error.value.status_code == 409
    assert session.commits == commits_before_edit
    assert lead.assessment["preparation"]["submission_attempt"]["status"] == "ready_for_manual_submission"
    assert lead.assessment["preparation"]["draft_hash"] == lead.assessment["preparation"]["submission_attempt"]["draft_hash"]



def _submitted_opportunity():
    lead, session, _ = _prepared_and_approved()
    asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    ))
    attempt = lead.assessment["preparation"]["submission_attempt"]
    asyncio.run(main.record_income_opportunity_submission_result(
        lead.id,
        _submission_result_payload(attempt, "submitted"),
        session,
    ))
    return lead, session, attempt


def _client_response_payload(attempt, response, **overrides):
    values = {
        "attempt_id": attempt["attempt_id"],
        "response": response,
        "owner_confirmed": True,
        "evidence_note": "I reviewed the client message and recorded its explicit response accurately.",
    }
    values.update(overrides)
    return main.IncomeOpportunityClientResponseIn(**values)


@pytest.mark.parametrize(
    ("response", "expected_status"),
    [
        ("accepted", "accepted"),
        ("declined", "rejected"),
        ("revision_requested", "applied"),
        ("no_response", "applied"),
    ],
)
def test_client_response_is_owner_attested_and_does_not_verify_income(response, expected_status):
    lead, session, attempt = _submitted_opportunity()

    result = asyncio.run(main.record_income_opportunity_client_response(
        lead.id,
        _client_response_payload(attempt, response),
        session,
    ))

    event = lead.assessment["client_response"]
    assert result is lead
    assert lead.status == expected_status
    assert event["response"] == response
    assert event["response_source"] == "owner_attestation"
    assert event["attempt_id"] == attempt["attempt_id"]
    assert lead.actual_income_verified is False
    assert lead.assessment["actual_income_verified"] is False
    assert session.commits == 5


def test_revision_request_can_be_followed_by_later_client_acceptance():
    lead, session, attempt = _submitted_opportunity()

    asyncio.run(main.record_income_opportunity_client_response(
        lead.id,
        _client_response_payload(attempt, "revision_requested"),
        session,
    ))
    asyncio.run(main.record_income_opportunity_client_response(
        lead.id,
        _client_response_payload(
            attempt,
            "accepted",
            evidence_note="The client confirmed acceptance after reviewing the revised scope and delivery details.",
        ),
        session,
    ))

    history = lead.assessment["client_response_history"]
    assert [item["response"] for item in history] == ["revision_requested", "accepted"]
    assert lead.assessment["client_response"]["response"] == "accepted"
    assert lead.status == "accepted"
    assert lead.actual_income_verified is False


def test_client_response_rejects_wrong_attempt_and_missing_owner_confirmation():
    lead, session, attempt = _submitted_opportunity()

    mismatch = _client_response_payload(
        attempt,
        "accepted",
        attempt_id="00000000-0000-0000-0000-000000000000",
    )
    with pytest.raises(HTTPException) as mismatch_error:
        asyncio.run(main.record_income_opportunity_client_response(lead.id, mismatch, session))
    assert mismatch_error.value.status_code == 409

    unconfirmed = _client_response_payload(attempt, "accepted", owner_confirmed=False)
    with pytest.raises(HTTPException) as confirmation_error:
        asyncio.run(main.record_income_opportunity_client_response(lead.id, unconfirmed, session))
    assert confirmation_error.value.status_code == 422
    assert lead.status == "applied"
    assert "client_response_history" not in lead.assessment


def test_client_response_requires_a_current_submitted_attempt():
    lead, session, _ = _prepared_and_approved()
    payload = main.IncomeOpportunityClientResponseIn(
        attempt_id="00000000-0000-0000-0000-000000000000",
        response="accepted",
        owner_confirmed=True,
        evidence_note="The client explicitly confirmed acceptance in a message reviewed by the owner.",
    )

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.record_income_opportunity_client_response(lead.id, payload, session))

    assert error.value.status_code == 409
    assert lead.status == "prepared"
    assert session.commits == 2



def _accepted_opportunity():
    lead, session, attempt = _submitted_opportunity()
    asyncio.run(main.record_income_opportunity_client_response(
        lead.id,
        _client_response_payload(attempt, "accepted"),
        session,
    ))
    return lead, session, attempt


def _delivery_start_payload(attempt, **overrides):
    values = {
        "attempt_id": attempt["attempt_id"],
        "owner_confirmed": True,
        "evidence_note": "I confirmed the client acceptance and the agreed delivery milestones before starting work.",
    }
    values.update(overrides)
    return main.IncomeOpportunityDeliveryStartIn(**values)


def _accepted_and_started_delivery():
    lead, session, attempt = _accepted_opportunity()
    asyncio.run(main.start_income_opportunity_delivery(
        lead.id,
        _delivery_start_payload(attempt),
        session,
    ))
    return lead, session, attempt, lead.assessment["delivery"]


def _milestone_update_payload(delivery, milestone, action, **overrides):
    values = {
        "delivery_id": delivery["delivery_id"],
        "milestone_id": milestone["milestone_id"],
        "action": action,
        "owner_confirmed": True,
        "evidence_note": "I reviewed the work evidence and confirm this milestone status accurately.",
    }
    values.update(overrides)
    return main.IncomeOpportunityMilestoneUpdateIn(**values)


def _delivery_complete_payload(delivery, **overrides):
    values = {
        "delivery_id": delivery["delivery_id"],
        "owner_confirmed": True,
        "evidence_note": "I reviewed the completed deliverables against every agreed milestone and confirm handoff.",
    }
    values.update(overrides)
    return main.IncomeOpportunityDeliveryCompleteIn(**values)


def test_start_delivery_requires_acceptance_and_creates_hash_bound_milestones():
    lead, session, attempt = _accepted_opportunity()

    result = asyncio.run(main.start_income_opportunity_delivery(
        lead.id,
        _delivery_start_payload(attempt),
        session,
    ))

    delivery = lead.assessment["delivery"]
    assert result is lead
    assert lead.status == "in_progress"
    assert delivery["submission_attempt_id"] == attempt["attempt_id"]
    assert delivery["proposal_hash"] == lead.assessment["preparation"]["draft_hash"]
    assert [item["title"] for item in delivery["milestones"]] == [
        "Scope confirmation", "Sample delivery", "Final handoff"
    ]
    assert all(item["status"] == "pending" for item in delivery["milestones"])
    assert delivery["history"][0]["event"] == "delivery_started"
    assert lead.actual_income_verified is False
    assert session.commits == 6


def test_start_delivery_rejects_missing_acceptance_or_empty_agreed_milestones():
    lead, session, attempt = _submitted_opportunity()
    with pytest.raises(HTTPException) as unaccepted:
        asyncio.run(main.start_income_opportunity_delivery(
            lead.id, _delivery_start_payload(attempt), session
        ))
    assert unaccepted.value.status_code == 409
    assert lead.status == "applied"

    lead, session, attempt = _accepted_opportunity()
    prep = dict(lead.assessment["preparation"])
    prep["milestones"] = []
    lead.assessment = {**lead.assessment, "preparation": prep}
    with pytest.raises(HTTPException) as missing:
        asyncio.run(main.start_income_opportunity_delivery(
            lead.id, _delivery_start_payload(attempt), session
        ))
    assert missing.value.status_code == 409
    assert lead.status == "accepted"


def test_start_delivery_requires_matching_attempt_owner_confirmation_and_is_one_time():
    lead, session, attempt = _accepted_opportunity()

    with pytest.raises(HTTPException) as mismatch:
        asyncio.run(main.start_income_opportunity_delivery(
            lead.id,
            _delivery_start_payload(attempt, attempt_id="00000000-0000-0000-0000-000000000000"),
            session,
        ))
    assert mismatch.value.status_code == 409

    with pytest.raises(HTTPException) as unconfirmed:
        asyncio.run(main.start_income_opportunity_delivery(
            lead.id, _delivery_start_payload(attempt, owner_confirmed=False), session
        ))
    assert unconfirmed.value.status_code == 422

    asyncio.run(main.start_income_opportunity_delivery(
        lead.id, _delivery_start_payload(attempt), session
    ))
    with pytest.raises(HTTPException) as duplicate:
        asyncio.run(main.start_income_opportunity_delivery(
            lead.id, _delivery_start_payload(attempt), session
        ))
    assert duplicate.value.status_code == 409


def test_milestone_updates_enforce_state_order_and_keep_evidence_history():
    lead, session, _, delivery = _accepted_and_started_delivery()
    milestone = delivery["milestones"][0]

    with pytest.raises(HTTPException) as wrong_order:
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id, _milestone_update_payload(delivery, milestone, "completed"), session
        ))
    assert wrong_order.value.status_code == 409

    asyncio.run(main.update_income_opportunity_delivery_milestone(
        lead.id, _milestone_update_payload(delivery, milestone, "started"), session
    ))
    updated = lead.assessment["delivery"]["milestones"][0]
    assert updated["status"] == "in_progress"
    assert updated["started_at"]

    asyncio.run(main.update_income_opportunity_delivery_milestone(
        lead.id,
        _milestone_update_payload(lead.assessment["delivery"], updated, "blocked"),
        session,
    ))
    updated = lead.assessment["delivery"]["milestones"][0]
    assert updated["status"] == "blocked"

    asyncio.run(main.update_income_opportunity_delivery_milestone(
        lead.id,
        _milestone_update_payload(lead.assessment["delivery"], updated, "started"),
        session,
    ))
    updated = lead.assessment["delivery"]["milestones"][0]
    assert updated["status"] == "in_progress"

    asyncio.run(main.update_income_opportunity_delivery_milestone(
        lead.id,
        _milestone_update_payload(lead.assessment["delivery"], updated, "completed"),
        session,
    ))
    updated = lead.assessment["delivery"]["milestones"][0]
    assert updated["status"] == "completed"
    assert updated["completed_at"]
    assert [event["action"] for event in updated["history"]] == [
        "started", "blocked", "started", "completed"
    ]
    assert lead.status == "in_progress"
    assert lead.actual_income_verified is False


def test_milestone_update_rejects_unknown_milestone_wrong_delivery_and_missing_confirmation():
    lead, session, _, delivery = _accepted_and_started_delivery()
    milestone = delivery["milestones"][0]

    wrong_delivery = _milestone_update_payload(
        delivery, milestone, "started", delivery_id="00000000-0000-0000-0000-000000000000"
    )
    with pytest.raises(HTTPException) as delivery_error:
        asyncio.run(main.update_income_opportunity_delivery_milestone(lead.id, wrong_delivery, session))
    assert delivery_error.value.status_code == 409

    unknown = _milestone_update_payload(
        delivery, milestone, "started", milestone_id="0" * 32
    )
    with pytest.raises(HTTPException) as milestone_error:
        asyncio.run(main.update_income_opportunity_delivery_milestone(lead.id, unknown, session))
    assert milestone_error.value.status_code == 404

    unconfirmed = _milestone_update_payload(delivery, milestone, "started", owner_confirmed=False)
    with pytest.raises(HTTPException) as confirmation_error:
        asyncio.run(main.update_income_opportunity_delivery_milestone(lead.id, unconfirmed, session))
    assert confirmation_error.value.status_code == 422
    assert lead.assessment["delivery"]["milestones"][0]["status"] == "pending"


def test_delivery_cannot_complete_until_all_milestones_are_complete_and_owner_confirms():
    lead, session, _, delivery = _accepted_and_started_delivery()
    with pytest.raises(HTTPException) as incomplete:
        asyncio.run(main.complete_income_opportunity_delivery(
            lead.id, _delivery_complete_payload(delivery), session
        ))
    assert incomplete.value.status_code == 409
    assert lead.status == "in_progress"

    # Complete every agreed milestone with its own evidence event.
    for item in list(lead.assessment["delivery"]["milestones"]):
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id,
            _milestone_update_payload(lead.assessment["delivery"], item, "started"),
            session,
        ))
        current = next(
            milestone for milestone in lead.assessment["delivery"]["milestones"]
            if milestone["milestone_id"] == item["milestone_id"]
        )
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id,
            _milestone_update_payload(lead.assessment["delivery"], current, "completed"),
            session,
        ))

    delivery = lead.assessment["delivery"]
    unconfirmed = _delivery_complete_payload(delivery, owner_confirmed=False)
    with pytest.raises(HTTPException) as confirmation:
        asyncio.run(main.complete_income_opportunity_delivery(lead.id, unconfirmed, session))
    assert confirmation.value.status_code == 422

    result = asyncio.run(main.complete_income_opportunity_delivery(
        lead.id, _delivery_complete_payload(delivery), session
    ))
    assert result is lead
    assert lead.status == "completed"
    assert lead.assessment["delivery"]["status"] == "owner_reported_completed"
    assert lead.assessment["delivery"]["completed_at"]
    assert lead.assessment["delivery"]["completion_evidence"]
    assert lead.assessment["delivery"]["history"][-1]["event"] == "delivery_owner_reported_completed"
    assert lead.actual_income_verified is False
    assert lead.assessment["actual_income_verified"] is False


def test_completed_milestone_cannot_be_rewritten_and_delivery_hash_is_guarded():
    lead, session, _, delivery = _accepted_and_started_delivery()
    milestone = delivery["milestones"][0]
    asyncio.run(main.update_income_opportunity_delivery_milestone(
        lead.id, _milestone_update_payload(delivery, milestone, "started"), session
    ))
    milestone = lead.assessment["delivery"]["milestones"][0]
    asyncio.run(main.update_income_opportunity_delivery_milestone(
        lead.id, _milestone_update_payload(lead.assessment["delivery"], milestone, "completed"), session
    ))
    completed = lead.assessment["delivery"]["milestones"][0]
    with pytest.raises(HTTPException) as locked:
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id,
            _milestone_update_payload(lead.assessment["delivery"], completed, "started"),
            session,
        ))
    assert locked.value.status_code == 409

    prep = dict(lead.assessment["preparation"])
    prep["proposal_body"] = prep["proposal_body"] + " changed"
    lead.assessment = {**lead.assessment, "preparation": prep}
    remaining = lead.assessment["delivery"]["milestones"][1]
    with pytest.raises(HTTPException) as changed:
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id,
            _milestone_update_payload(lead.assessment["delivery"], remaining, "completed"),
            session,
        ))
    assert changed.value.status_code == 409
    assert lead.actual_income_verified is False



class FakeInvoiceSession(FakeSession):
    def __init__(self, lead, ledger_entries=None):
        super().__init__(lead)
        self.ledger_entries = {entry.id: entry for entry in (ledger_entries or [])}

    async def get(self, model, key, **kwargs):
        if model is main.IncomeLedgerEntry:
            return self.ledger_entries.get(key)
        return await super().get(model, key, **kwargs)


def _completed_delivery_opportunity():
    lead, session, attempt, _ = _accepted_and_started_delivery()
    for item in list(lead.assessment["delivery"]["milestones"]):
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id, _milestone_update_payload(lead.assessment["delivery"], item, "started"), session
        ))
        current = next(
            milestone for milestone in lead.assessment["delivery"]["milestones"]
            if milestone["milestone_id"] == item["milestone_id"]
        )
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id, _milestone_update_payload(lead.assessment["delivery"], current, "completed"), session
        ))
    asyncio.run(main.complete_income_opportunity_delivery(
        lead.id, _delivery_complete_payload(lead.assessment["delivery"]), session
    ))
    return lead, session, attempt


def _invoice_prepare_payload(**overrides):
    values = {
        "invoice_number": "INV-2026-001",
        "client_name": "Example Client Ltd",
        "billing_contact": "accounts@example-client.test",
        "description": "Research dataset, quality checks, and final findings report delivery.",
        "currency": "USD",
        "subtotal": "100.00",
        "tax_amount": "10.00",
        "due_date": "2027-01-20",
        "payment_terms": "Payment is due within 30 calendar days of invoice issuance.",
    }
    values.update(overrides)
    return main.IncomeOpportunityInvoicePrepareIn(**values)


def _invoice_approval_payload(invoice, **overrides):
    values = {
        "invoice_hash": invoice["invoice_hash"],
        "owner_confirmed": True,
        "evidence_note": "I checked client billing identity, agreed scope, tax and amount against the contract.",
    }
    values.update(overrides)
    return main.IncomeOpportunityInvoiceApprovalIn(**values)


def _invoice_issue_payload(invoice, **overrides):
    values = {
        "invoice_hash": invoice["invoice_hash"],
        "owner_confirmed": True,
        "external_reference": "client-invoice-portal-8831",
        "evidence_note": "I issued this exact approved invoice in the client billing portal and checked its reference.",
    }
    values.update(overrides)
    return main.IncomeOpportunityInvoiceIssueIn(**values)


def _invoice_reconcile_payload(invoice, ledger_entry, **overrides):
    values = {
        "invoice_hash": invoice["invoice_hash"],
        "ledger_entry_id": ledger_entry.id,
        "owner_confirmed": True,
        "evidence_note": "I reviewed the verified receipt and allocated it to this exact issued invoice.",
    }
    values.update(overrides)
    return main.IncomeOpportunityInvoiceReconcileIn(**values)


def _fake_verified_ledger_entry(entry_id, amount, currency="USD", **overrides):
    values = {
        "id": entry_id,
        "provider": "Verified Payout Provider",
        "provider_transaction_id": "txn-" + entry_id[-4:],
        "amount": Decimal(str(amount)),
        "currency": currency,
        "status": "received",
        "signature_verified": True,
        "actual_income_verified": True,
        "occurred_at": datetime.fromisoformat("2027-01-05T10:00:00+00:00"),
        "invoice_id": None,
        "income_opportunity_id": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _prepare_approve_and_issue_invoice(lead, session):
    asyncio.run(main.prepare_income_opportunity_invoice(lead.id, _invoice_prepare_payload(), session))
    invoice = lead.assessment["invoice"]
    asyncio.run(main.approve_income_opportunity_invoice(
        lead.id, _invoice_approval_payload(invoice), session
    ))
    invoice = lead.assessment["invoice"]
    asyncio.run(main.mark_income_opportunity_invoice_issued(
        lead.id, _invoice_issue_payload(invoice), session
    ))
    return lead.assessment["invoice"]


def test_invoice_can_only_be_prepared_after_completed_delivery():
    lead, session, _ = _accepted_opportunity()
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.prepare_income_opportunity_invoice(
            lead.id, _invoice_prepare_payload(), session
        ))
    assert error.value.status_code == 409
    assert "invoice" not in lead.assessment

    lead, session, _ = _completed_delivery_opportunity()
    result = asyncio.run(main.prepare_income_opportunity_invoice(
        lead.id, _invoice_prepare_payload(currency="usd"), session
    ))
    invoice = result.assessment["invoice"]
    assert lead.status == "completed"
    assert invoice["status"] == "draft"
    assert invoice["currency"] == "USD"
    assert invoice["subtotal"] == "100.00"
    assert invoice["tax_amount"] == "10.00"
    assert invoice["total_amount"] == "110.00"
    assert invoice["balance_due"] == "110.00"
    assert len(invoice["invoice_hash"]) == 64
    assert lead.actual_income_verified is False


def test_invoice_schema_rejects_bad_currency_precision_and_amounts():
    with pytest.raises(ValueError):
        _invoice_prepare_payload(currency="US")
    with pytest.raises(ValueError):
        _invoice_prepare_payload(subtotal="NaN")
    with pytest.raises(ValueError):
        _invoice_prepare_payload(subtotal="100.0000001")
    with pytest.raises(ValueError):
        _invoice_prepare_payload(subtotal="0")


def test_invoice_approval_is_bound_to_exact_invoice_draft_and_requires_owner_confirmation():
    lead, session, _ = _completed_delivery_opportunity()
    asyncio.run(main.prepare_income_opportunity_invoice(lead.id, _invoice_prepare_payload(), session))
    invoice = lead.assessment["invoice"]

    with pytest.raises(HTTPException) as stale:
        asyncio.run(main.approve_income_opportunity_invoice(
            lead.id, _invoice_approval_payload(invoice, invoice_hash="0" * 64), session
        ))
    assert stale.value.status_code == 409

    with pytest.raises(HTTPException) as unconfirmed:
        asyncio.run(main.approve_income_opportunity_invoice(
            lead.id, _invoice_approval_payload(invoice, owner_confirmed=False), session
        ))
    assert unconfirmed.value.status_code == 422
    assert invoice["status"] == "draft"

    asyncio.run(main.approve_income_opportunity_invoice(lead.id, _invoice_approval_payload(invoice), session))
    approved = lead.assessment["invoice"]
    assert approved["status"] == "approved_for_issuance"
    assert approved["approval"]["external_issue_performed"] is False

    with pytest.raises(HTTPException) as duplicate:
        asyncio.run(main.approve_income_opportunity_invoice(
            lead.id, _invoice_approval_payload(approved), session
        ))
    assert duplicate.value.status_code == 409


def test_invoice_requires_approval_before_manual_issue_and_cannot_be_issued_twice():
    lead, session, _ = _completed_delivery_opportunity()
    asyncio.run(main.prepare_income_opportunity_invoice(lead.id, _invoice_prepare_payload(), session))
    invoice = lead.assessment["invoice"]

    with pytest.raises(HTTPException) as no_approval:
        asyncio.run(main.mark_income_opportunity_invoice_issued(
            lead.id, _invoice_issue_payload(invoice), session
        ))
    assert no_approval.value.status_code == 409

    asyncio.run(main.approve_income_opportunity_invoice(lead.id, _invoice_approval_payload(invoice), session))
    invoice = lead.assessment["invoice"]
    result = asyncio.run(main.mark_income_opportunity_invoice_issued(
        lead.id, _invoice_issue_payload(invoice), session
    ))
    issued = result.assessment["invoice"]
    assert issued["status"] == "issued"
    assert issued["external_reference"] == "client-invoice-portal-8831"
    assert issued["approval"]["status"] == "consumed_for_manual_issuance"
    assert issued["approval"]["external_issue_performed"] is False
    assert lead.status == "completed"
    assert lead.actual_income_verified is False

    with pytest.raises(HTTPException) as no_repeat:
        asyncio.run(main.mark_income_opportunity_invoice_issued(
            lead.id, _invoice_issue_payload(issued), session
        ))
    assert no_repeat.value.status_code == 409


def test_invoice_draft_cannot_be_edited_after_approval():
    lead, session, _ = _completed_delivery_opportunity()
    asyncio.run(main.prepare_income_opportunity_invoice(lead.id, _invoice_prepare_payload(), session))
    invoice = lead.assessment["invoice"]
    asyncio.run(main.approve_income_opportunity_invoice(lead.id, _invoice_approval_payload(invoice), session))
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.prepare_income_opportunity_invoice(
            lead.id, _invoice_prepare_payload(invoice_number="INV-REVISED"), session
        ))
    assert error.value.status_code == 409


def test_invoice_partial_and_full_reconciliation_use_verified_unclaimed_receipts():
    lead, session, _ = _completed_delivery_opportunity()
    _prepare_approve_and_issue_invoice(lead, session)
    invoice = lead.assessment["invoice"]
    first = _fake_verified_ledger_entry("10000000-0000-0000-0000-000000000001", "40.00")
    second = _fake_verified_ledger_entry("10000000-0000-0000-0000-000000000002", "70.00")
    invoice_session = FakeInvoiceSession(lead, [first, second])

    partial = asyncio.run(main.reconcile_income_opportunity_invoice_payment(
        lead.id, _invoice_reconcile_payload(invoice, first), invoice_session
    ))
    current = partial.assessment["invoice"]
    assert current["status"] == "partially_paid"
    assert current["amount_paid"] == "40.00"
    assert current["balance_due"] == "70.00"
    assert lead.status == "completed"
    assert lead.actual_income_verified is False
    assert first.invoice_id == current["invoice_id"]
    assert first.income_opportunity_id == lead.id

    full = asyncio.run(main.reconcile_income_opportunity_invoice_payment(
        lead.id, _invoice_reconcile_payload(current, second), invoice_session
    ))
    settled = full.assessment["invoice"]
    assert settled["status"] == "paid"
    assert settled["amount_paid"] == "110.00"
    assert settled["balance_due"] == "0.00"
    assert settled["paid_at"]
    assert len(settled["reconciliations"]) == 2
    assert lead.status == "received"
    assert lead.actual_income_verified is True
    assert lead.assessment["actual_income_verified"] is True
    assert second.invoice_id == settled["invoice_id"]
    assert second.income_opportunity_id == lead.id


def test_invoice_reconciliation_excludes_reversed_history_when_accepting_replacement_receipt():
    lead, session, _ = _completed_delivery_opportunity()
    _prepare_approve_and_issue_invoice(lead, session)
    invoice = lead.assessment["invoice"]
    invoice["status"] = "partially_paid"
    invoice["amount_paid"] = "60.00"
    invoice["balance_due"] = "50.00"
    invoice["paid_at"] = None
    invoice["reconciliations"] = [
        {
            "reconciliation_id": "reversed-recon",
            "ledger_entry_id": "10000000-0000-0000-0000-000000000010",
            "amount": "50.00",
            "currency": "USD",
            "status": "reversed",
        },
        {
            "reconciliation_id": "remaining-recon",
            "ledger_entry_id": "10000000-0000-0000-0000-000000000011",
            "amount": "60.00",
            "currency": "USD",
            "status": "received",
        },
    ]
    invoice["invoice_hash"] = main._income_opportunity_invoice_hash(invoice)
    lead.status = "completed"
    lead.actual_income_verified = False

    reversed_receipt = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000010", "50.00",
        status="reversed",
        invoice_id=invoice["invoice_id"],
        income_opportunity_id=lead.id,
    )
    remaining_receipt = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000011", "60.00",
        invoice_id=invoice["invoice_id"],
        income_opportunity_id=lead.id,
    )
    replacement_receipt = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000012", "50.00",
    )
    invoice_session = FakeInvoiceSession(
        lead, [reversed_receipt, remaining_receipt, replacement_receipt]
    )

    result = asyncio.run(main.reconcile_income_opportunity_invoice_payment(
        lead.id,
        _invoice_reconcile_payload(invoice, replacement_receipt),
        invoice_session,
    ))

    settled = result.assessment["invoice"]
    assert settled["status"] == "paid"
    assert settled["amount_paid"] == "110.00"
    assert settled["balance_due"] == "0.00"
    assert len(settled["reconciliations"]) == 3
    assert settled["reconciliations"][0]["status"] == "reversed"
    assert lead.status == "received"
    assert lead.actual_income_verified is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"signature_verified": False},
        {"actual_income_verified": False},
        {"status": "pending"},
    ],
)
def test_invoice_reconciliation_rejects_unverified_or_unsettled_receipts(overrides):
    lead, session, _ = _completed_delivery_opportunity()
    _prepare_approve_and_issue_invoice(lead, session)
    invoice = lead.assessment["invoice"]
    entry = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000003", "110.00", **overrides
    )
    invoice_session = FakeInvoiceSession(lead, [entry])
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.reconcile_income_opportunity_invoice_payment(
            lead.id, _invoice_reconcile_payload(invoice, entry), invoice_session
        ))
    assert error.value.status_code == 409
    assert lead.assessment["invoice"]["status"] == "issued"
    assert entry.invoice_id is None
    assert lead.actual_income_verified is False


def test_invoice_reconciliation_rejects_reused_receipt_currency_mismatch_and_overpayment():
    lead, session, _ = _completed_delivery_opportunity()
    _prepare_approve_and_issue_invoice(lead, session)
    invoice = lead.assessment["invoice"]
    wrong_currency = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000004", "110.00", currency="EUR"
    )
    overpayment = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000005", "111.00"
    )
    reused = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000006", "110.00",
        invoice_id="another-invoice", income_opportunity_id="b" * 64
    )
    invoice_session = FakeInvoiceSession(lead, [wrong_currency, overpayment, reused])

    for entry in (wrong_currency, overpayment, reused):
        with pytest.raises(HTTPException) as error:
            asyncio.run(main.reconcile_income_opportunity_invoice_payment(
                lead.id, _invoice_reconcile_payload(invoice, entry), invoice_session
            ))
        assert error.value.status_code == 409
    assert lead.status == "completed"
    assert lead.actual_income_verified is False


def test_invoice_reconciliation_requires_owner_confirmation_and_exact_invoice_hash():
    lead, session, _ = _completed_delivery_opportunity()
    _prepare_approve_and_issue_invoice(lead, session)
    invoice = lead.assessment["invoice"]
    entry = _fake_verified_ledger_entry("10000000-0000-0000-0000-000000000007", "110.00")
    invoice_session = FakeInvoiceSession(lead, [entry])

    with pytest.raises(HTTPException) as stale:
        asyncio.run(main.reconcile_income_opportunity_invoice_payment(
            lead.id, _invoice_reconcile_payload(invoice, entry, invoice_hash="0" * 64), invoice_session
        ))
    assert stale.value.status_code == 409

    with pytest.raises(HTTPException) as unconfirmed:
        asyncio.run(main.reconcile_income_opportunity_invoice_payment(
            lead.id, _invoice_reconcile_payload(invoice, entry, owner_confirmed=False), invoice_session
        ))
    assert unconfirmed.value.status_code == 422
    assert entry.invoice_id is None
    assert lead.actual_income_verified is False


def test_full_income_lifecycle_reaches_received_only_after_verified_receipt():
    lead = _lead()
    session = FakeSession(lead)

    asyncio.run(main.assess_income_opportunity(lead.id, _payload(), session))
    assert lead.status == "assessed"
    assert lead.actual_income_verified is False

    qualification = main.IncomeOpportunityQualificationIn(
        owner_confirmed=True,
        evidence_note="Checked the original opportunity, eligibility, payout country and payment method.",
    )
    asyncio.run(main.qualify_income_opportunity(lead.id, qualification, session))
    assert lead.status == "eligible"
    assert lead.actual_income_verified is False

    draft = _preparation_payload()
    asyncio.run(main.prepare_income_opportunity(lead.id, draft, session))
    preparation = lead.assessment["preparation"]
    approval = main.IncomeOpportunityPreparationApprovalIn(
        draft_hash=preparation["draft_hash"],
        owner_confirmed=True,
        evidence_note="Reviewed the exact proposal, compensation, payment terms and destination.",
    )
    asyncio.run(main.approve_income_opportunity_preparation(lead.id, approval, session))
    assert lead.status == "prepared"
    assert lead.actual_income_verified is False

    asyncio.run(main.start_income_opportunity_submission(
        lead.id, _start_submission_payload(lead), session
    ))
    attempt = lead.assessment["preparation"]["submission_attempt"]
    asyncio.run(main.record_income_opportunity_submission_result(
        lead.id, _submission_result_payload(attempt, "submitted"), session
    ))
    assert lead.status == "applied"
    assert lead.actual_income_verified is False

    asyncio.run(main.record_income_opportunity_client_response(
        lead.id, _client_response_payload(attempt, "accepted"), session
    ))
    assert lead.status == "accepted"
    assert lead.actual_income_verified is False

    asyncio.run(main.start_income_opportunity_delivery(
        lead.id, _delivery_start_payload(attempt), session
    ))
    assert lead.status == "in_progress"
    delivery = lead.assessment["delivery"]

    for initial_milestone in list(delivery["milestones"]):
        current_delivery = lead.assessment["delivery"]
        current_milestone = next(
            item for item in current_delivery["milestones"]
            if item["milestone_id"] == initial_milestone["milestone_id"]
        )
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id,
            _milestone_update_payload(current_delivery, current_milestone, "started"),
            session,
        ))

        current_delivery = lead.assessment["delivery"]
        current_milestone = next(
            item for item in current_delivery["milestones"]
            if item["milestone_id"] == initial_milestone["milestone_id"]
        )
        asyncio.run(main.update_income_opportunity_delivery_milestone(
            lead.id,
            _milestone_update_payload(current_delivery, current_milestone, "completed"),
            session,
        ))

    delivery = lead.assessment["delivery"]
    asyncio.run(main.complete_income_opportunity_delivery(
        lead.id, _delivery_complete_payload(delivery), session
    ))
    assert lead.status == "completed"
    assert lead.actual_income_verified is False

    asyncio.run(main.prepare_income_opportunity_invoice(
        lead.id, _invoice_prepare_payload(), session
    ))
    invoice = lead.assessment["invoice"]
    asyncio.run(main.approve_income_opportunity_invoice(
        lead.id, _invoice_approval_payload(invoice), session
    ))
    invoice = lead.assessment["invoice"]
    asyncio.run(main.mark_income_opportunity_invoice_issued(
        lead.id, _invoice_issue_payload(invoice), session
    ))
    invoice = lead.assessment["invoice"]
    assert lead.actual_income_verified is False

    # This simulated receipt is a test double; it is not a bank or provider event.
    receipt = _fake_verified_ledger_entry(
        "10000000-0000-0000-0000-000000000099", invoice["total_amount"]
    )
    invoice_session = FakeInvoiceSession(lead, [receipt])
    result = asyncio.run(main.reconcile_income_opportunity_invoice_payment(
        lead.id, _invoice_reconcile_payload(invoice, receipt), invoice_session
    ))

    settled_invoice = result.assessment["invoice"]
    assert settled_invoice["status"] == "paid"
    assert settled_invoice["balance_due"] == "0.00"
    assert lead.status == "received"
    assert lead.actual_income_verified is True
    assert lead.assessment["actual_income_verified"] is True
    assert receipt.invoice_id == settled_invoice["invoice_id"]
    assert receipt.income_opportunity_id == lead.id

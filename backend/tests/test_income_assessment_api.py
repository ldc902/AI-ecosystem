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
    assert session.commits == 4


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

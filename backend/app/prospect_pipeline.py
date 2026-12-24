"""Anonymised private-product prospect stages linked to accepted pilots and verified receipts."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from uuid import uuid4
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.channel_performance import (
    ChannelPerformanceError, selected_plan_channel_ids, summarize_channel_performance,
)
from app.models import (
    IncomeLedgerEntry,
    IncomeOpportunityLead,
    WorkspaceProductChannelPerformanceSnapshot,
    WorkspaceProductCommercialPilot,
    WorkspaceProductProspectStageEvent,
)

MANUAL_PROSPECT_STAGES = frozenset({
    "identified", "qualified", "demo_completed", "proposal_prepared", "proposal_sent", "lost",
})
ALL_PROSPECT_STAGES = (
    "identified", "qualified", "demo_completed", "proposal_prepared",
    "proposal_sent", "paid_pilot_accepted", "lost",
)
_STAGE_RANK = {
    "identified": 0,
    "qualified": 1,
    "demo_completed": 2,
    "proposal_prepared": 3,
    "proposal_sent": 4,
    "paid_pilot_accepted": 5,
    "lost": 5,
}
_TERMINAL_STAGES = frozenset({"paid_pilot_accepted", "lost"})
_OPAQUE_REFERENCE = re.compile(r"^(?:prospect|lead)-[a-z0-9][a-z0-9_-]{1,60}$", re.IGNORECASE)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_PHONE = re.compile(r"(?:\+?\d[\d .()/-]{6,}\d)")


class ProspectPipelineError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def _value(item: Any, key: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(key, default)
    return getattr(item, key, default)


def _utc(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        return datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def validate_opaque_prospect_reference(value: str) -> str:
    cleaned = str(value or "").strip().lower()
    if not _OPAQUE_REFERENCE.fullmatch(cleaned):
        raise ProspectPipelineError(
            "Use an opaque reference such as prospect-001; never put a person's name, email, or phone number in this field."
        )
    return cleaned


def prospect_stage_record_matches_task(task: str) -> bool:
    """Require an explicit request to record an already-observed prospect stage."""
    normalized = " ".join(str(task or "").lower().split())
    if not normalized:
        return False
    if re.search(
        r"\b(?:don't|do not|never|avoid|without)\b.{0,100}\b(?:record|log|capture|"
        r"prospect stage|prospect pipeline|lead stage)\b",
        normalized,
    ):
        return False
    action = re.search(r"\b(?:record|log|capture|enter|save|track)\b", normalized)
    subject = re.search(
        r"\b(?:prospect stage|prospect pipeline stage|lead stage|prospect progression)\b",
        normalized,
    )
    return bool(action and subject)


def prospect_stage_owner_confirmation_matches_task(task: str, event: Any) -> bool:
    """A tool payload alone cannot manufacture an owner-confirmed prospect observation."""
    normalized = " ".join(str(task or "").lower().split())
    confirmed = bool(re.search(
        r"\bi\s+(?:explicitly\s+)?(?:confirm|attest)\b|"
        r"\bowner[- ]confirmed\b|\bconfirmed by the owner\b|"
        r"\bthe owner confirms?\b|\bthe owner attests?\b",
        normalized,
    ))
    if not confirmed:
        return False
    reference = str(_value(event, "prospect_reference", "") or "").lower()
    stage = str(_value(event, "stage", "") or "").lower()
    if not reference or stage not in MANUAL_PROSPECT_STAGES:
        return False
    reference_pattern = rf"\bprospect reference\b[\s\S]{{0,48}}?\b{re.escape(reference)}\b"
    stage_pattern = rf"\bstage\b[\s\S]{{0,32}}?\b{re.escape(stage)}\b"
    return bool(re.search(reference_pattern, normalized) and re.search(stage_pattern, normalized))


def _same_event(existing: Any, payload: Any, product_id: str) -> bool:
    fields = (
        "event_reference", "plan_id", "prospect_reference", "channel_id", "stage",
        "buyer_segment", "evidence_note", "evidence_url",
    )
    if _value(existing, "product_id") != product_id:
        return False
    for field in fields:
        if _value(existing, field) != _value(payload, field):
            return False
    return (
        _utc(_value(existing, "observed_at")) == _utc(_value(payload, "observed_at"))
        and _value(existing, "owner_confirmed") is True
        and _value(existing, "event_source") == "owner_attestation"
    )


async def _latest_prospect_event(session: Any, product_id: str, prospect_reference: str):
    return await session.scalar(
        select(WorkspaceProductProspectStageEvent)
        .where(
            WorkspaceProductProspectStageEvent.product_id == product_id,
            WorkspaceProductProspectStageEvent.prospect_reference == prospect_reference,
        )
        .order_by(
            WorkspaceProductProspectStageEvent.observed_at.desc(),
            WorkspaceProductProspectStageEvent.recorded_at.desc(),
            WorkspaceProductProspectStageEvent.id.desc(),
        )
        .limit(1)
        .with_for_update()
    )


def _validate_progression(latest: Any, *, plan_id: str, channel_id: str, buyer_segment: str, stage: str, observed_at: datetime) -> None:
    if latest is None:
        if stage != "identified":
            raise ProspectPipelineError("A prospect must first be recorded at the identified stage.")
        return
    if _value(latest, "plan_id") != plan_id or _value(latest, "channel_id") != channel_id:
        raise ProspectPipelineError("A prospect's acquisition plan and channel cannot be rewritten.", 409)
    if _value(latest, "buyer_segment") != buyer_segment:
        raise ProspectPipelineError("A prospect's anonymised buyer segment cannot be rewritten.", 409)
    previous_stage = str(_value(latest, "stage") or "")
    if previous_stage in _TERMINAL_STAGES:
        raise ProspectPipelineError("This prospect is already in a terminal stage; use a new opaque reference for a new prospect.", 409)
    if stage not in _STAGE_RANK or _STAGE_RANK[stage] < _STAGE_RANK.get(previous_stage, 0):
        raise ProspectPipelineError("Prospect stages cannot move backwards; append the next evidence-backed stage.", 409)
    if observed_at < _utc(_value(latest, "observed_at")):
        raise ProspectPipelineError("A prospect-stage event cannot be backdated before its latest recorded stage.", 409)


async def append_prospect_stage_event(session: Any, product: Any, payload: Any):
    """Append an idempotent owner-attested prospect event for a product's saved channel plan."""
    if not getattr(product, "created_by_agent_id", None):
        raise ProspectPipelineError("Prospect tracking requires a product assigned to an agent's private workspace.", 409)
    if _value(payload, "owner_confirmed") is not True:
        raise ProspectPipelineError("Explicit owner confirmation is required to record a prospect stage.")
    stage = str(_value(payload, "stage") or "")
    if stage not in MANUAL_PROSPECT_STAGES:
        raise ProspectPipelineError("Paid-pilot acceptance is recorded only by the accepted-pilot workflow.")
    try:
        prospect_reference = validate_opaque_prospect_reference(_value(payload, "prospect_reference"))
        available_channels = selected_plan_channel_ids(product, _value(payload, "plan_id"))
    except ChannelPerformanceError as exc:
        raise ProspectPipelineError(str(exc), exc.status_code) from exc
    channel_id = str(_value(payload, "channel_id") or "")
    if channel_id not in available_channels:
        raise ProspectPipelineError("The selected channel is not part of the referenced go-to-market plan.")

    event_reference = str(_value(payload, "event_reference") or "").strip()
    statement = select(WorkspaceProductProspectStageEvent).where(
        WorkspaceProductProspectStageEvent.product_id == product.id,
        WorkspaceProductProspectStageEvent.event_reference == event_reference,
    )
    existing = await session.scalar(statement)
    if existing is not None:
        if _same_event(existing, payload, product.id):
            return existing, False
        raise ProspectPipelineError("This event_reference already exists with different data; append a new reference.", 409)

    observed_at = _utc(_value(payload, "observed_at"))
    latest = await _latest_prospect_event(session, product.id, prospect_reference)
    _validate_progression(
        latest,
        plan_id=str(_value(payload, "plan_id")),
        channel_id=channel_id,
        buyer_segment=str(_value(payload, "buyer_segment")),
        stage=stage,
        observed_at=observed_at,
    )
    event = WorkspaceProductProspectStageEvent(
        id=str(_value(payload, "id") or uuid4()),
        product_id=product.id,
        plan_id=str(_value(payload, "plan_id")),
        prospect_reference=prospect_reference,
        event_reference=event_reference,
        channel_id=channel_id,
        stage=stage,
        buyer_segment=str(_value(payload, "buyer_segment")),
        observed_at=observed_at,
        evidence_note=str(_value(payload, "evidence_note")),
        evidence_url=_value(payload, "evidence_url"),
        owner_confirmed=True,
        event_source="owner_attestation",
        commercial_pilot_id=None,
    )
    session.add(event)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raced = await session.scalar(statement)
        if raced is not None and _same_event(raced, payload, product.id):
            return raced, False
        raise ProspectPipelineError("The prospect-stage event conflicts with an existing record.", 409)
    await session.refresh(event)
    return event, True


async def create_accepted_pilot_stage_event(session: Any, product: Any, pilot: Any) -> Any | None:
    """Append the terminal prospect stage in the same transaction as a real accepted-pilot record."""
    prospect_reference = str(getattr(pilot, "prospect_reference", None) or "")
    if not prospect_reference:
        return None
    latest = await _latest_prospect_event(session, product.id, prospect_reference)
    plan_id = str(getattr(pilot, "source_plan_id", None) or "")
    channel_id = str(getattr(pilot, "source_channel_id", None) or "")
    if latest is None or _value(latest, "stage") != "proposal_sent":
        raise ProspectPipelineError(
            "A prospect must have an owner-confirmed proposal_sent stage before a paid pilot can be linked.",
            409,
        )
    _validate_progression(
        latest,
        plan_id=plan_id,
        channel_id=channel_id,
        buyer_segment=str(pilot.buyer_segment),
        stage="paid_pilot_accepted",
        observed_at=_utc(pilot.accepted_at),
    )
    event = WorkspaceProductProspectStageEvent(
        id=str(uuid4()),
        product_id=product.id,
        plan_id=plan_id,
        prospect_reference=prospect_reference,
        event_reference=f"paid-pilot-{pilot.id}",
        channel_id=channel_id,
        stage="paid_pilot_accepted",
        buyer_segment=str(pilot.buyer_segment),
        observed_at=_utc(pilot.accepted_at),
        evidence_note=str(pilot.evidence_note),
        evidence_url=pilot.evidence_url,
        owner_confirmed=True,
        event_source="owner_attestation",
        commercial_pilot_id=pilot.id,
    )
    session.add(event)
    await session.flush()
    return event


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 6)


def _amount(value: Any) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal("0")
    return amount if amount.is_finite() else Decimal("0")


def summarize_product_prospect_pipeline(
    events: list[Any],
    pilots: list[Any],
    leads: list[Any],
    ledger_entries: list[Any],
    *,
    plan_id: str,
    has_more_events: bool = False,
    channel_snapshots: list[Any] | None = None,
    plan_channels: set[str] | None = None,
) -> dict[str, Any]:
    """Summarize latest stages by opaque reference and cash only from verified ledger receipts."""
    scoped = [
        item for item in events
        if _value(item, "plan_id") == plan_id
        and _value(item, "stage") in ALL_PROSPECT_STAGES
    ]

    performance_summary = summarize_channel_performance(
        channel_snapshots or [],
        plan_id=plan_id,
    )
    performance_by_channel = {
        str(item["channel_id"]): item
        for item in performance_summary["channels"]
    }
    history: dict[str, list[Any]] = defaultdict(list)
    for item in scoped:
        history[str(_value(item, "prospect_reference"))].append(item)

    latest_by_reference: dict[str, Any] = {}
    for reference, records in history.items():
        latest_by_reference[reference] = max(
            records,
            key=lambda item: (
                _utc(_value(item, "observed_at")),
                _utc(_value(item, "recorded_at")),
                str(_value(item, "id", "")),
            ),
        )

    counts = Counter(str(_value(item, "stage")) for item in latest_by_reference.values())
    for stage in ALL_PROSPECT_STAGES:
        counts.setdefault(stage, 0)
    stage_progression = {
        "identified": len(latest_by_reference),
        "qualified": sum(1 for item in latest_by_reference.values() if _STAGE_RANK[str(_value(item, "stage"))] >= 1 and _value(item, "stage") != "lost"),
        "demo_completed": sum(1 for item in latest_by_reference.values() if _STAGE_RANK[str(_value(item, "stage"))] >= 2 and _value(item, "stage") != "lost"),
        "proposal_prepared": sum(1 for item in latest_by_reference.values() if _STAGE_RANK[str(_value(item, "stage"))] >= 3 and _value(item, "stage") != "lost"),
        "proposal_sent": sum(1 for item in latest_by_reference.values() if _STAGE_RANK[str(_value(item, "stage"))] >= 4 and _value(item, "stage") != "lost"),
        "paid_pilot_accepted": counts["paid_pilot_accepted"],
        "lost": counts["lost"],
    }

    channel_groups: dict[str, list[Any]] = defaultdict(list)
    for item in latest_by_reference.values():
        channel_groups[str(_value(item, "channel_id"))].append(item)
    channel_funnels = []
    for channel_id, items in sorted(channel_groups.items()):
        channel_counts = Counter(str(_value(item, "stage")) for item in items)
        accepted = channel_counts["paid_pilot_accepted"]
        channel_identified = len(items)
        channel_qualified = sum(1 for item in items if _STAGE_RANK[str(_value(item, "stage"))] >= 1 and _value(item, "stage") != "lost")
        channel_proposals = sum(1 for item in items if _STAGE_RANK[str(_value(item, "stage"))] >= 4 and _value(item, "stage") != "lost")
        channel_funnels.append({
            "channel_id": channel_id,
            "prospect_records": channel_identified,
            "latest_stage_counts": {stage: channel_counts[stage] for stage in ALL_PROSPECT_STAGES},
            "conversion_rates": {
                "identified_to_qualified": _ratio(channel_qualified, channel_identified),
                "qualified_to_proposal_sent": _ratio(channel_proposals, channel_qualified),
                "proposal_sent_to_paid_pilot": _ratio(accepted, channel_proposals),
            },
        })

    lead_by_id = {str(_value(item, "id")): item for item in leads}
    ledger_by_lead: dict[str, list[Any]] = defaultdict(list)
    for item in ledger_entries:
        lead_id = str(_value(item, "income_opportunity_id") or "")
        if (
            lead_id in lead_by_id
            and _value(item, "status") == "received"
            and _value(item, "signature_verified") is True
            and _value(item, "actual_income_verified") is True
        ):
            ledger_by_lead[lead_id].append(item)

    contracted_by_currency: dict[str, Decimal] = defaultdict(Decimal)
    invoiced_by_currency: dict[str, Decimal] = defaultdict(Decimal)
    received_by_currency: dict[str, Decimal] = defaultdict(Decimal)
    contracted_by_channel_currency: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    invoiced_by_channel_currency: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    received_by_channel_currency: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    accepted_pilot_counts_by_channel: Counter[str] = Counter()
    accepted_pilots = []
    linked_pilot_ids = set()
    accepted_events = {
        str(_value(item, "commercial_pilot_id")): item
        for item in latest_by_reference.values()
        if _value(item, "stage") == "paid_pilot_accepted"
        and _value(item, "commercial_pilot_id")
    }
    for pilot in pilots:
        reference = str(_value(pilot, "prospect_reference") or "")
        pilot_id = str(_value(pilot, "id") or "")
        if not reference or pilot_id not in accepted_events:
            continue
        accepted_event = accepted_events[pilot_id]
        if _value(accepted_event, "prospect_reference") != reference:
            continue
        if _value(pilot, "source_plan_id") != plan_id:
            continue
        channel_id = str(_value(pilot, "source_channel_id") or "")
        # Attribution is anchored to the terminal prospect event, not merely
        # the mutable-looking metadata on the linked commercial-pilot row.
        if not channel_id or _value(accepted_event, "channel_id") != channel_id:
            continue
        linked_pilot_ids.add(pilot_id)
        accepted_pilot_counts_by_channel[channel_id] += 1
        currency = str(_value(pilot, "currency") or "").upper()
        contract_amount = _amount(_value(pilot, "amount"))
        contracted_by_currency[currency] += contract_amount
        contracted_by_channel_currency[channel_id][currency] += contract_amount
        lead_id = str(_value(pilot, "income_opportunity_id") or "")
        lead = lead_by_id.get(lead_id)
        invoice = {}
        if lead is not None and isinstance(_value(lead, "assessment"), dict):
            possible_invoice = _value(lead, "assessment").get("invoice")
            if isinstance(possible_invoice, dict):
                invoice = possible_invoice
        invoice_status = str(invoice.get("status") or "not_issued").casefold()
        invoice_total = invoice.get("total_amount")
        invoice_currency = str(invoice.get("currency") or "").strip().upper()
        # Only a manually issued invoice belongs in the invoiced-value total.
        # A saved draft or approved-for-issuance document is not yet an invoice.
        if (
            invoice_status in {"issued", "partially_paid", "paid"}
            and invoice_total is not None
            and invoice_currency
        ):
            invoice_amount = _amount(invoice_total)
            invoiced_by_currency[invoice_currency] += invoice_amount
            invoiced_by_channel_currency[channel_id][invoice_currency] += invoice_amount
        verified_receipts = ledger_by_lead.get(lead_id, [])
        for receipt in verified_receipts:
            receipt_currency = str(_value(receipt, "currency") or "").upper()
            receipt_amount = _amount(_value(receipt, "amount"))
            received_by_currency[receipt_currency] += receipt_amount
            received_by_channel_currency[channel_id][receipt_currency] += receipt_amount
        accepted_pilots.append({
            "prospect_reference": reference,
            "channel_id": _value(pilot, "source_channel_id"),
            "pilot_id": pilot_id,
            "income_opportunity_id": lead_id,
            "accepted_at": _utc(_value(pilot, "accepted_at")).isoformat(),
            "contract_value": format(_amount(_value(pilot, "amount")), "f"),
            "contract_currency": currency,
            "invoice_status": invoice_status,
            "invoice_currency": invoice_currency or None,
            "invoice_total_amount": (
                format(_amount(invoice_total), "f")
                if invoice_status in {"issued", "partially_paid", "paid"} and invoice_total is not None
                else None
            ),
            "income_workflow_status": _value(lead, "status") if lead is not None else "missing_linked_income_record",
            "actual_income_verified": bool(_value(lead, "actual_income_verified", False)) if lead is not None else False,
            "verified_receipt_count": len(verified_receipts),
        })

    latest_prospects = [
        {
            "prospect_reference": str(_value(item, "prospect_reference")),
            "channel_id": str(_value(item, "channel_id")),
            "latest_stage": str(_value(item, "stage")),
            "buyer_segment": str(_value(item, "buyer_segment")),
            "observed_at": _utc(_value(item, "observed_at")).isoformat(),
            "event_count": len(history.get(str(_value(item, "prospect_reference")), [])),
        }
        for item in latest_by_reference.values()
    ]
    latest_prospects.sort(
        key=lambda item: (item["observed_at"], item["prospect_reference"]),
        reverse=True,
    )

    channel_ids = (
        set(channel_groups)
        | set(performance_by_channel)
        | set(plan_channels or set())
        | set(accepted_pilot_counts_by_channel)
    )
    channel_economics = []
    for channel_id in sorted(channel_ids):
        prospects = channel_groups.get(channel_id, [])
        latest_stage_counts = Counter(str(_value(item, "stage")) for item in prospects)
        for stage in ALL_PROSPECT_STAGES:
            latest_stage_counts.setdefault(stage, 0)
        latest_performance = performance_by_channel.get(channel_id)
        performance_snapshot = None
        if latest_performance is not None:
            spend = latest_performance["owner_reported_spend"]
            performance_snapshot = {
                "snapshot_id": latest_performance["latest_snapshot_id"],
                "observed_at": latest_performance["latest_observed_at"],
                "cumulative_metrics": latest_performance["cumulative_metrics"],
                "owner_reported_spend": {
                    "amount": spend["amount"],
                    "currency": spend["currency"],
                    "cost_per_qualified_lead": spend["cost_per_qualified_lead"],
                },
                "evidence": latest_performance["evidence"],
            }
        channel_economics.append({
            "channel_id": channel_id,
            "prospect_record_count": len(prospects),
            "latest_stage_counts": dict(latest_stage_counts),
            "accepted_paid_pilot_count": accepted_pilot_counts_by_channel[channel_id],
            "performance_snapshot": performance_snapshot,
            "contract_value_by_currency": {
                key: format(value, "f")
                for key, value in sorted(contracted_by_channel_currency[channel_id].items())
            },
            "invoice_value_by_currency": {
                key: format(value, "f")
                for key, value in sorted(invoiced_by_channel_currency[channel_id].items())
            },
            "verified_received_cash_by_currency": {
                key: format(value, "f")
                for key, value in sorted(received_by_channel_currency[channel_id].items())
            },
        })

    return {
        "plan_id": plan_id,
        "summary_status": "partial" if has_more_events else "complete",
        "latest_prospects": latest_prospects,
        "prospect_record_count": len(latest_by_reference),
        "event_count": len(scoped),
        "latest_stage_counts": dict(counts),
        "funnel_progression_counts": stage_progression,
        "channel_funnels": channel_funnels,
        "channel_economics": channel_economics,
        "paid_pilot_count": len(accepted_pilots),
        "accepted_paid_pilots": accepted_pilots,
        "contract_value_by_currency": {key: format(value, "f") for key, value in sorted(contracted_by_currency.items())},
        "invoice_value_by_currency": {key: format(value, "f") for key, value in sorted(invoiced_by_currency.items())},
        "verified_received_cash_by_currency": {key: format(value, "f") for key, value in sorted(received_by_currency.items())},
        "has_more_events": bool(has_more_events),
        "interpretation_guardrails": {
            "prospect_references_are_anonymised_records_not_verified_distinct_people": True,
            "stage_source": "owner_attestation",
            "proposal_sent_means_owner_reports_prior_submission_not_agent_outreach": True,
            "contract_value_is_not_received_cash": True,
            "invoice_value_is_not_received_cash": True,
            "invoice_value_basis": "Only invoices in issued, partially_paid, or paid status are included; drafts and approvals are excluded.",
            "channel_attribution_basis": "Accepted-pilot contract, invoice, and cash outcomes are attributed to the owner-recorded source channel that matches the terminal accepted-pilot prospect event.",
            "channel_spend_basis": "Spend and qualified-lead metrics are the latest cumulative owner-attested channel snapshot; measurement periods may not align with contract or receipt dates.",
            "channel_comparison_is_profit_or_roi": False,
            "cash_source": "Only current signature-verified received entries in the trusted income ledger are included; pending, failed, and reversed entries are excluded.",
            "independent_prospect_verification": False,
            "external_actions_performed": False,
        },
    }


async def load_product_prospect_pipeline(
    session: Any,
    product: Any,
    *,
    plan_id: str,
    limit: int = 1000,
) -> dict[str, Any]:
    """Load bounded prospect, pilot, invoice and receipt evidence for one private product plan."""
    if not getattr(product, "created_by_agent_id", None):
        raise ProspectPipelineError("Prospect tracking requires a product assigned to an agent's private workspace.", 409)
    try:
        plan_channels = selected_plan_channel_ids(product, plan_id)
    except ChannelPerformanceError as exc:
        raise ProspectPipelineError(str(exc), exc.status_code) from exc
    statement = (
        select(WorkspaceProductProspectStageEvent)
        .where(
            WorkspaceProductProspectStageEvent.product_id == product.id,
            WorkspaceProductProspectStageEvent.plan_id == plan_id,
        )
        .order_by(
            WorkspaceProductProspectStageEvent.observed_at.desc(),
            WorkspaceProductProspectStageEvent.recorded_at.desc(),
            WorkspaceProductProspectStageEvent.id.desc(),
        )
        .limit(limit + 1)
    )
    rows = list((await session.scalars(statement)).all())
    has_more = len(rows) > limit
    events = rows[:limit]
    # Query one newest cumulative measurement per selected channel. Do not sum
    # snapshots or let a high-volume channel crowd another channel out of the page.
    channel_snapshots = []
    for channel_id in sorted(plan_channels):
        latest_snapshot = await session.scalar(
            select(WorkspaceProductChannelPerformanceSnapshot)
            .where(
                WorkspaceProductChannelPerformanceSnapshot.product_id == product.id,
                WorkspaceProductChannelPerformanceSnapshot.plan_id == plan_id,
                WorkspaceProductChannelPerformanceSnapshot.channel_id == channel_id,
            )
            .order_by(
                WorkspaceProductChannelPerformanceSnapshot.observed_at.desc(),
                WorkspaceProductChannelPerformanceSnapshot.recorded_at.desc(),
                WorkspaceProductChannelPerformanceSnapshot.id.desc(),
            )
            .limit(1)
        )
        if latest_snapshot is not None:
            channel_snapshots.append(latest_snapshot)
    pilot_statement = select(WorkspaceProductCommercialPilot).where(
        WorkspaceProductCommercialPilot.product_id == product.id,
        WorkspaceProductCommercialPilot.source_plan_id == plan_id,
        WorkspaceProductCommercialPilot.prospect_reference.is_not(None),
    )
    pilots = list((await session.scalars(pilot_statement)).all())
    accepted_references = {
        str(_value(item, "prospect_reference"))
        for item in events
        if _value(item, "stage") == "paid_pilot_accepted"
    }
    pilots = [item for item in pilots if str(_value(item, "prospect_reference")) in accepted_references]
    lead_ids = [str(_value(item, "income_opportunity_id")) for item in pilots if _value(item, "income_opportunity_id")]
    leads = []
    ledger_entries = []
    if lead_ids:
        leads = list((await session.scalars(
            select(IncomeOpportunityLead).where(IncomeOpportunityLead.id.in_(lead_ids))
        )).all())
        ledger_entries = list((await session.scalars(
            select(IncomeLedgerEntry).where(IncomeLedgerEntry.income_opportunity_id.in_(lead_ids))
        )).all())
    return summarize_product_prospect_pipeline(
        events,
        pilots,
        leads,
        ledger_entries,
        plan_id=plan_id,
        has_more_events=has_more,
        channel_snapshots=channel_snapshots,
        plan_channels=plan_channels,
    )

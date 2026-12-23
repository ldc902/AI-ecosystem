"""Safe, explicit summaries of private product-validation observations.

These records are owner-attested research notes, not independent demand or
financial evidence. The helpers deliberately preserve the distinction between
feedback, commitment, sale, approved payment and received revenue.
"""

from collections import Counter
from datetime import datetime
from typing import Any


_OUTCOMES = ("positive", "neutral", "negative", "inconclusive")


def _iso(value: Any) -> str | None:
    return value.isoformat() if isinstance(value, datetime) else (str(value) if value else None)


def summarize_product_validation_evidence(
    product: Any,
    records: list[Any],
    *,
    has_more: bool = False,
) -> dict[str, Any]:
    """Return a bounded, non-promotional view of one agent-owned product's evidence."""
    safe_records: list[dict[str, Any]] = []
    outcome_counts = Counter()
    event_counts = Counter()
    reported_mentions = 0

    for item in records:
        outcome = str(getattr(item, "outcome", ""))
        event_type = str(getattr(item, "event_type", ""))
        if outcome in _OUTCOMES:
            outcome_counts[outcome] += 1
        if event_type:
            event_counts[event_type] += 1
        buyer_count = max(0, int(getattr(item, "buyer_count", 0) or 0))
        reported_mentions += buyer_count
        safe_records.append({
            "id": str(getattr(item, "id", "")),
            "event_type": event_type,
            "outcome": outcome,
            "buyer_segment": str(getattr(item, "buyer_segment", "")),
            "buyer_count_reported": buyer_count,
            "evidence_note": str(getattr(item, "evidence_note", ""))[:2000],
            "evidence_url": getattr(item, "evidence_url", None),
            "occurred_at": _iso(getattr(item, "occurred_at", None)),
            "recorded_at": _iso(getattr(item, "recorded_at", None)),
            "owner_confirmed": bool(getattr(item, "owner_confirmed", False)),
            "event_source": str(getattr(item, "event_source", "")),
        })

    for outcome in _OUTCOMES:
        outcome_counts.setdefault(outcome, 0)

    return {
        "status": "observations_found" if safe_records else "no_observations_recorded",
        "product": {
            "id": str(getattr(product, "id", "")),
            "name": str(getattr(product, "name", "")),
            "description": str(getattr(product, "description", "")),
        },
        "summary": {
            "record_count": len(safe_records),
            "outcome_record_counts": dict(outcome_counts),
            "event_type_record_counts": dict(event_counts),
            "reported_buyer_mentions_not_unique": reported_mentions,
            "buyer_mentions_are_not_deduplicated": True,
            "has_more_records": bool(has_more),
        },
        "evidence_records": safe_records,
        "independent_verification": False,
        "commercial_state": {
            "paid_customers_established": False,
            "signed_commitments_established": False,
            "sales_established": False,
            "approved_payments_established": False,
            "revenue_established": False,
        },
        "interpretation": [
            "Every record is an owner-attested observation; it has not been independently authenticated by this tool.",
            "A record count counts observations, not distinct buyers. The reported buyer counts may refer to overlapping people across events.",
            "Positive interviews, prototype feedback, waitlist responses, pilot interest or a pilot proposal do not establish a signed commitment, purchase, completed paid pilot or revenue.",
            "Use negative and neutral observations as well as positive observations when reassessing the product and its offer.",
            "Revenue must be established only by the separate accepted-work, invoice and trusted payment-reconciliation lifecycle.",
        ],
    }

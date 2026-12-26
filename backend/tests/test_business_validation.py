from datetime import datetime, timezone
from types import SimpleNamespace

from app.business_validation import summarize_product_validation_evidence


def test_validation_summary_preserves_observation_vs_commercial_state():
    product = SimpleNamespace(
        id="product-1",
        name="Prototype",
        description="A private validation prototype.",
    )
    records = [
        SimpleNamespace(
            id="evidence-1",
            event_type="problem_interview",
            outcome="positive",
            buyer_segment="Operations teams",
            buyer_count=3,
            evidence_note="Owner-reported problem interview summary.",
            evidence_url="https://evidence.example.org/summary",
            occurred_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
            owner_confirmed=True,
            event_source="owner_attestation",
        ),
        SimpleNamespace(
            id="evidence-2",
            event_type="pilot_interest",
            outcome="neutral",
            buyer_segment="Operations teams",
            buyer_count=2,
            evidence_note="The buyer asked for more information.",
            evidence_url=None,
            occurred_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            recorded_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            owner_confirmed=True,
            event_source="owner_attestation",
        ),
    ]

    result = summarize_product_validation_evidence(product, records, has_more=True)

    assert result["status"] == "observations_found"
    assert result["product"]["id"] == "product-1"
    assert result["summary"]["record_count"] == 2
    assert result["summary"]["outcome_record_counts"] == {
        "positive": 1, "neutral": 1, "negative": 0, "inconclusive": 0,
    }
    assert result["summary"]["reported_buyer_mentions_not_unique"] == 5
    assert result["summary"]["buyer_mentions_are_not_deduplicated"] is True
    assert result["summary"]["has_more_records"] is True
    assert result["independent_verification"] is False
    assert all(value is False for value in result["commercial_state"].values())
    assert "overlapping people" in result["interpretation"][1]


def test_validation_summary_handles_empty_history_without_inventing_results():
    product = SimpleNamespace(id="product-empty", name="Unvalidated", description="")
    result = summarize_product_validation_evidence(product, [])

    assert result["status"] == "no_observations_recorded"
    assert result["summary"]["record_count"] == 0
    assert result["summary"]["reported_buyer_mentions_not_unique"] == 0
    assert result["evidence_records"] == []
    assert result["commercial_state"]["revenue_established"] is False

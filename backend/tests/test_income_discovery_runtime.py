import pytest

from app.income_discovery_runtime import (
    discover_income_opportunities,
    normalize_income_opportunity,
    transition_income_opportunity,
)


class FakeSource:
    def __init__(self, name, rows=(), error=None):
        self.name = name
        self.rows = rows
        self.error = error

    async def search(self, query, *, limit):
        if self.error:
            raise RuntimeError(self.error)
        return self.rows[:limit]


def listing(url="https://example.com/work/1", **overrides):
    value = {
        "name": "Paid research study",
        "category": "research_and_data",
        "source_url": url,
        "gross_payout": 120,
        "estimated_hours": 3,
        "payout_currency": "USD",
        "payment_terms": "After approved completion",
        "eligibility": "Residents of supported regions",
        "lawful": True,
        "platform_compliant": True,
    }
    value.update(overrides)
    return value


@pytest.mark.asyncio
async def test_discovery_normalizes_deduplicates_and_ranks_source_evidence():
    result = await discover_income_opportunities(
        "paid research study",
        [
            FakeSource("research-board", [listing(), listing("https://example.com/work/2", gross_payout=40)]),
            FakeSource("mirror", [listing()]),
        ],
    )
    assert result["sources_queried"] == 2
    assert len(result["opportunities"]) == 2
    assert result["opportunities"][0]["source_name"] == "research-board"
    assert result["opportunities"][0]["status"] == "discovered"
    assert result["opportunities"][0]["actual_income_verified"] is False
    assert result["discovery_is_not_authorization"] is True


@pytest.mark.asyncio
async def test_source_failure_does_not_discard_other_adapter_results():
    result = await discover_income_opportunities(
        "contract",
        [FakeSource("down", error="offline"), FakeSource("healthy", [listing()])],
    )
    assert len(result["opportunities"]) == 1
    assert result["issues"][0]["source"] == "down"


def test_normalization_requires_source_url_currency_and_valid_estimates():
    with pytest.raises(ValueError):
        normalize_income_opportunity(listing(source_url="file:///etc/passwd"), source_name="bad")
    with pytest.raises(ValueError):
        normalize_income_opportunity(listing(payout_currency=""), source_name="bad")
    with pytest.raises(ValueError):
        normalize_income_opportunity(listing(estimated_hours=0), source_name="bad")


def test_payment_lifecycle_requires_evidence_and_does_not_conflate_approval_with_receipt():
    item = normalize_income_opportunity(listing(), source_name="board")
    item = transition_income_opportunity(item, "assessed")
    item = transition_income_opportunity(item, "eligible")
    item = transition_income_opportunity(item, "prepared")
    item = transition_income_opportunity(item, "applied")
    item = transition_income_opportunity(item, "accepted")
    item = transition_income_opportunity(item, "completed")
    with pytest.raises(ValueError):
        transition_income_opportunity(item, "approved_for_payment")
    item = transition_income_opportunity(item, "approved_for_payment", evidence="Provider approval record")
    assert item["actual_income_verified"] is False
    item = transition_income_opportunity(item, "received", evidence="Verified payout transaction")
    assert item["actual_income_verified"] is True
    item = transition_income_opportunity(item, "reconciled", evidence="Matched bank ledger entry")
    assert item["status"] == "reconciled"


def test_illegal_state_jump_is_rejected():
    item = normalize_income_opportunity(listing(), source_name="board")
    with pytest.raises(ValueError):
        transition_income_opportunity(item, "received", evidence="untrusted text")

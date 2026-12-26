import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main
from app.models import IncomeOpportunityLead


def _lead(
    identifier: str,
    *,
    name: str,
    category: str = "research_and_data",
    source_name: str = "public_search",
    source_url: str | None = None,
    evidence_title: str = "",
    evidence_excerpt: str = "",
    payout: str | None = None,
    currency: str | None = None,
    economics_complete: bool = False,
    status: str = "discovered",
    days_ago: int = 0,
) -> IncomeOpportunityLead:
    now = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return IncomeOpportunityLead(
        id=identifier * 64,
        name=name,
        category=category,
        source_name=source_name,
        source_url=source_url or f"https://opportunities.example/{identifier}",
        evidence_id=None,
        evidence_title=evidence_title,
        evidence_excerpt=evidence_excerpt,
        published_at=None,
        expires_at=None,
        gross_payout=Decimal(payout) if payout is not None else None,
        payout_currency=currency,
        estimated_hours=Decimal("4") if economics_complete else None,
        payment_terms=None,
        payment_timing=None,
        eligibility=None,
        location=None,
        required_capabilities=[],
        economics_complete=economics_complete,
        status=status,
        actual_income_verified=False,
        assessment=None,
        assessment_evidence=None,
        assessed_at=None,
        first_run_id=None,
        last_run_id=None,
        discovered_at=now,
        last_seen_at=now,
        created_at=now,
        updated_at=now,
    )


async def _run_list_query(**kwargs):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(IncomeOpportunityLead.__table__.create)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            session.add_all([
                _lead(
                    "a",
                    name="Remote 100% research contributor",
                    evidence_excerpt="Applicants complete paid research reviews.",
                    payout="150",
                    currency="USD",
                    economics_complete=True,
                    days_ago=2,
                ),
                _lead(
                    "b",
                    name="Research data analyst",
                    category="data",
                    evidence_title="Data analysis contract",
                    payout="75",
                    currency="EUR",
                    economics_complete=True,
                    days_ago=1,
                ),
                _lead(
                    "c",
                    name="Writing contributor",
                    category="writing",
                    payout=None,
                    currency=None,
                    economics_complete=False,
                    days_ago=3,
                ),
                _lead(
                    "d",
                    name="Closed research listing",
                    payout="300",
                    currency="USD",
                    economics_complete=True,
                    status="expired",
                    days_ago=4,
                ),
            ])
            await session.commit()
            return await main.list_income_opportunities(session=session, **kwargs)
    finally:
        await engine.dispose()


def test_income_lead_list_combines_category_currency_economics_and_minimum_filters():
    result = asyncio.run(_run_list_query(
        category="RESEARCH_AND_DATA",
        currency="usd",
        economics_complete=True,
        min_gross_payout=Decimal("100"),
        status="discovered",
    ))

    assert [item.name for item in result] == ["Remote 100% research contributor"]


def test_income_lead_list_search_treats_like_wildcards_as_literal_text():
    result = asyncio.run(_run_list_query(search="100%"))

    assert [item.name for item in result] == ["Remote 100% research contributor"]


def test_income_lead_list_search_matches_source_evidence_fields():
    result = asyncio.run(_run_list_query(search="Data analysis contract"))

    assert [item.name for item in result] == ["Research data analyst"]


def test_income_lead_list_sorts_payout_with_unknown_amounts_last_and_stable_ties():
    result = asyncio.run(_run_list_query(sort_by="gross_payout", sort_order="desc"))

    assert [item.name for item in result] == [
        "Closed research listing",
        "Remote 100% research contributor",
        "Research data analyst",
        "Writing contributor",
    ]


def test_income_lead_list_supports_name_sort_and_existing_pagination():
    result = asyncio.run(_run_list_query(
        sort_by="name",
        sort_order="asc",
        limit=2,
        offset=1,
    ))

    assert [item.name for item in result] == [
        "Remote 100% research contributor",
        "Research data analyst",
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"sort_by": "unknown"},
        {"sort_order": "sideways"},
        {"currency": "U$D"},
        {"search": "x" * 161},
        {"category": "x" * 81},
        {"min_gross_payout": Decimal("-0.01")},
    ],
)
def test_income_lead_list_rejects_invalid_filters_before_querying(kwargs):
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.list_income_opportunities(session=None, **kwargs))

    assert error.value.status_code == 400

import asyncio
import hashlib
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.income_opportunity_store import (
    expire_due_income_opportunities,
    persist_income_discovery_leads,
)
from app.models import IncomeOpportunityLead, RunRecord


def _lead(url="https://jobs.example.org/role/42", **overrides):
    value = {
        "name": "Remote paid research role",
        "category": "research_and_data",
        "source_name": "public_web_research",
        "source_url": url,
        "evidence_id": "research-R1-S1",
        "evidence_title": "Remote researcher listing",
        "evidence_excerpt": "Applicants must be in supported countries.",
        "published_at": "2026-12-18",
        "required_capabilities": ["research", "analysis"],
        "gross_payout": None,
        "payout_currency": None,
        "estimated_hours": None,
    }
    value.update(overrides)
    return value


def test_income_leads_are_persisted_deduplicated_and_never_counted_as_cash():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(RunRecord.__table__.create)
            await connection.run_sync(IncomeOpportunityLead.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as session:
                session.add_all([
                    RunRecord(id="run-a", prompt="Discover paid work", strategy="parallel", status="completed"),
                    RunRecord(id="run-b", prompt="Refresh paid work", strategy="parallel", status="completed"),
                ])
                await session.commit()

            async with factory() as session:
                first = await persist_income_discovery_leads(
                    session, run_id="run-a", leads=[_lead()]
                )
                await session.commit()
                assert first == {"created": 1, "refreshed": 0, "rejected": 0, "processed": 1}

            async with factory() as session:
                row = (await session.scalars(select(IncomeOpportunityLead))).one()
                row.status = "assessed"
                await session.commit()

            async with factory() as session:
                second = await persist_income_discovery_leads(
                    session,
                    run_id="run-b",
                    leads=[_lead(evidence_excerpt="A newer public source excerpt.")],
                    now=datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc),
                )
                await session.commit()
                assert second == {"created": 0, "refreshed": 1, "rejected": 0, "processed": 1}

            async with factory() as session:
                row = (await session.scalars(select(IncomeOpportunityLead))).one()
                assert row.status == "assessed"
                assert row.actual_income_verified is False
                assert row.gross_payout is None
                assert row.estimated_hours is None
                assert row.first_run_id == "run-a"
                assert row.last_run_id == "run-b"
                assert row.evidence_excerpt == "A newer public source excerpt."
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_income_lead_persistence_rejects_private_urls_and_caps_batch_size():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(RunRecord.__table__.create)
            await connection.run_sync(IncomeOpportunityLead.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as session:
                session.add(RunRecord(
                    id="run-a", prompt="Discover paid work", strategy="parallel", status="completed"
                ))
                await session.commit()
            async with factory() as session:
                result = await persist_income_discovery_leads(
                    session,
                    run_id="run-a",
                    leads=[_lead("http://127.0.0.1/private"), *[
                        _lead(f"https://jobs.example.org/role/{index}")
                        for index in range(60)
                    ]],
                )
                await session.commit()
                assert result["rejected"] == 1
                assert result["processed"] == 49
                assert result["created"] == 49
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_income_lead_store_deduplicates_tracking_variants_but_keeps_source_url_evidence():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(RunRecord.__table__.create)
            await connection.run_sync(IncomeOpportunityLead.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as session:
                session.add(RunRecord(
                    id="run-a", prompt="Discover paid work", strategy="parallel", status="completed"
                ))
                await session.commit()

            async with factory() as session:
                result = await persist_income_discovery_leads(
                    session,
                    run_id="run-a",
                    leads=[
                        _lead("HTTPS://JOBS.EXAMPLE.ORG:443/Role/42/?utm_source=scan&job=42#apply"),
                        _lead("https://jobs.example.org/Role/42?job=42&fbclid=tracking"),
                    ],
                )
                await session.commit()
                assert result == {
                    "created": 1,
                    "refreshed": 1,
                    "rejected": 0,
                    "processed": 2,
                }

            async with factory() as session:
                rows = list((await session.scalars(select(IncomeOpportunityLead))).all())
                assert len(rows) == 1
                # The first observed original URL remains reviewable;
                # canonicalization affects identity only, not stored evidence.
                assert rows[0].source_url == (
                    "HTTPS://JOBS.EXAMPLE.ORG:443/Role/42/?utm_source=scan&job=42#apply"
                )
                assert rows[0].actual_income_verified is False
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_partial_refresh_preserves_previously_observed_income_evidence():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(RunRecord.__table__.create)
            await connection.run_sync(IncomeOpportunityLead.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with factory() as session:
                session.add_all([
                    RunRecord(id="run-a", prompt="Discover paid work", strategy="parallel", status="completed"),
                    RunRecord(id="run-b", prompt="Refresh paid work", strategy="parallel", status="completed"),
                ])
                await session.commit()

            original = _lead(
                evidence_id="source-evidence-123",
                evidence_title="Verified researcher listing",
                evidence_excerpt="The source states that payment follows approved completion.",
                published_at="2026-12-18",
                expires_at="2027-01-15T23:59:00Z",
                payment_terms="Paid after approved completion.",
                payment_timing="Within 14 days.",
                eligibility="Applicants in supported regions.",
                location="Remote",
                required_capabilities=["research", "analysis"],
            )
            async with factory() as session:
                await persist_income_discovery_leads(
                    session, run_id="run-a", leads=[original]
                )
                await session.commit()

            # A later search hit for the same URL omits details that were
            # explicitly present in the first source observation.
            partial = _lead(
                evidence_id=None,
                evidence_title="",
                evidence_excerpt="",
                published_at=None,
                expires_at=None,
                payment_terms=None,
                payment_timing=None,
                eligibility=None,
                location=None,
                required_capabilities=[],
            )
            async with factory() as session:
                result = await persist_income_discovery_leads(
                    session, run_id="run-b", leads=[partial]
                )
                await session.commit()
                assert result == {
                    "created": 0,
                    "refreshed": 1,
                    "rejected": 0,
                    "processed": 1,
                }

            async with factory() as session:
                row = (await session.scalars(select(IncomeOpportunityLead))).one()
                assert row.evidence_id == "source-evidence-123"
                assert row.evidence_title == "Verified researcher listing"
                assert row.evidence_excerpt == "The source states that payment follows approved completion."
                assert row.published_at == "2026-12-18"
                assert row.expires_at == "2027-01-15T23:59:00Z"
                assert row.payment_terms == "Paid after approved completion."
                assert row.payment_timing == "Within 14 days."
                assert row.eligibility == "Applicants in supported regions."
                assert row.location == "Remote"
                assert row.required_capabilities == ["research", "analysis"]
                assert row.last_run_id == "run-b"
        finally:
            await engine.dispose()

    asyncio.run(scenario())



def test_explicit_expiry_marks_only_open_income_leads_expired_on_refresh():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(RunRecord.__table__.create)
            await connection.run_sync(IncomeOpportunityLead.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        initial_time = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        refresh_time = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        try:
            async with factory() as session:
                session.add_all([
                    RunRecord(id="expiry-run-a", prompt="Discover paid work", strategy="parallel", status="completed"),
                    RunRecord(id="expiry-run-b", prompt="Refresh paid work", strategy="parallel", status="completed"),
                ])
                await session.commit()

            async with factory() as session:
                await persist_income_discovery_leads(
                    session,
                    run_id="expiry-run-a",
                    leads=[
                        _lead(
                            "https://jobs.example.org/assessed",
                            expires_at="2026-12-22",
                        ),
                        _lead(
                            "https://jobs.example.org/accepted",
                            expires_at="2026-12-24",
                        ),
                    ],
                    now=initial_time,
                )
                await session.commit()

            async with factory() as session:
                assessed = await session.get(
                    IncomeOpportunityLead,
                    hashlib.sha256(
                        b"https://jobs.example.org/assessed"
                    ).hexdigest(),
                )
                accepted = await session.get(
                    IncomeOpportunityLead,
                    hashlib.sha256(
                        b"https://jobs.example.org/accepted"
                    ).hexdigest(),
                )
                assessed.status = "assessed"
                accepted.status = "accepted"
                await session.commit()

            async with factory() as session:
                result = await persist_income_discovery_leads(
                    session,
                    run_id="expiry-run-b",
                    leads=[
                        # The source's partial refresh omits the old expiry.
                        _lead(
                            "https://jobs.example.org/assessed",
                            expires_at=None,
                            evidence_excerpt="Partial refresh only.",
                        ),
                        # Even an expired provider listing must not regress accepted work.
                        _lead(
                            "https://jobs.example.org/accepted",
                            expires_at="2026-12-21",
                            evidence_excerpt="Provider later displayed a closed deadline.",
                        ),
                        _lead(
                            "https://jobs.example.org/newly-expired",
                            expires_at="2026-12-20",
                        ),
                    ],
                    now=refresh_time,
                )
                await session.commit()
                assert result == {
                    "created": 1,
                    "refreshed": 2,
                    "rejected": 0,
                    "processed": 3,
                }

            async with factory() as session:
                assessed = await session.get(
                    IncomeOpportunityLead,
                    hashlib.sha256(b"https://jobs.example.org/assessed").hexdigest(),
                )
                assert assessed.status == "expired"
                accepted = await session.get(
                    IncomeOpportunityLead,
                    hashlib.sha256(
                        b"https://jobs.example.org/accepted"
                    ).hexdigest(),
                )
                newly_expired = await session.get(
                    IncomeOpportunityLead,
                    hashlib.sha256(
                        b"https://jobs.example.org/newly-expired"
                    ).hexdigest(),
                )
                assert accepted.status == "accepted"
                assert newly_expired.status == "expired"
        finally:
            await engine.dispose()

    asyncio.run(scenario())



def test_periodic_income_expiry_sweep_expires_only_due_open_records():
    async def scenario():
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        async with engine.begin() as connection:
            await connection.run_sync(RunRecord.__table__.create)
            await connection.run_sync(IncomeOpportunityLead.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        now = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
        try:
            async with factory() as session:
                session.add_all([
                    IncomeOpportunityLead(
                        id="due-discovered", name="Due discovered", category="general",
                        source_name="board", source_url="https://jobs.example.org/due",
                        expires_at="2026-12-22",
                        expires_at_utc=datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc),
                        required_capabilities=[], status="discovered",
                        discovered_at=now, last_seen_at=now,
                    ),
                    IncomeOpportunityLead(
                        id="due-applied", name="Due applied", category="general",
                        source_name="board", source_url="https://jobs.example.org/applied",
                        expires_at="2026-12-22T10:00:00Z",
                        expires_at_utc=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
                        required_capabilities=[], status="applied",
                        discovered_at=now, last_seen_at=now,
                    ),
                    IncomeOpportunityLead(
                        id="accepted", name="Accepted work", category="general",
                        source_name="board", source_url="https://jobs.example.org/accepted",
                        expires_at="2026-12-20",
                        expires_at_utc=datetime(2026, 12, 21, 0, 0, tzinfo=timezone.utc),
                        required_capabilities=[], status="accepted",
                        discovered_at=now, last_seen_at=now,
                    ),
                    IncomeOpportunityLead(
                        id="future", name="Future deadline", category="general",
                        source_name="board", source_url="https://jobs.example.org/future",
                        expires_at="2026-12-24",
                        expires_at_utc=datetime(2026, 12, 25, 0, 0, tzinfo=timezone.utc),
                        required_capabilities=[], status="eligible",
                        discovered_at=now, last_seen_at=now,
                    ),
                    IncomeOpportunityLead(
                        id="unknown", name="Unknown deadline", category="general",
                        source_name="board", source_url="https://jobs.example.org/unknown",
                        expires_at="Apply by end of month",
                        expires_at_utc=None,
                        required_capabilities=[], status="discovered",
                        discovered_at=now, last_seen_at=now,
                    ),
                ])
                await session.commit()

            async with factory() as session:
                count = await expire_due_income_opportunities(session, now=now)
                await session.commit()
                assert count == 2

            async with factory() as session:
                states = {
                    row.id: row.status
                    for row in (await session.scalars(select(IncomeOpportunityLead))).all()
                }
                assert states == {
                    "due-discovered": "expired",
                    "due-applied": "expired",
                    "accepted": "accepted",
                    "future": "eligible",
                    "unknown": "discovered",
                }
        finally:
            await engine.dispose()

    asyncio.run(scenario())

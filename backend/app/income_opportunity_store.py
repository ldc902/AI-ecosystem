"""Durable persistence for public evidence-backed income opportunity leads.

Opportunity leads are research records. This module deliberately keeps them separate
from the inbound cash ledger and never marks a lead as applied, accepted, or paid.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

from sqlalchemy import case, func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.income_discovery_runtime import (
    canonicalize_income_source_url,
    income_expiry_at,
    income_expiry_is_past,
    normalize_income_lead,
)
from app.models import IncomeOpportunityLead


_EXPIRABLE_INCOME_STATES = ("discovered", "assessed", "eligible", "applied")


async def expire_due_income_opportunities(
    session: AsyncSession,
    *,
    now: datetime | None = None,
) -> int:
    """Expire due open leads using the indexed UTC deadline, without regressing work.

    The update is atomic and only targets research/submission states. Once work is
    accepted or underway, a source listing deadline cannot roll it backward.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("Income expiry sweep time must be timezone-aware.")
    current = current.astimezone(timezone.utc)
    result = await session.execute(
        update(IncomeOpportunityLead)
        .where(
            IncomeOpportunityLead.expires_at_utc.is_not(None),
            IncomeOpportunityLead.expires_at_utc <= current,
            IncomeOpportunityLead.status.in_(_EXPIRABLE_INCOME_STATES),
        )
        .values(status="expired", updated_at=current)
        .execution_options(synchronize_session=False)
    )
    return max(0, int(result.rowcount or 0))


MAX_INCOME_LEADS_PER_RUN = 50


def _canonical_source_url(value: str) -> str:
    return canonicalize_income_source_url(value)


def _decimal_or_none(value: Any, *, positive: bool = False) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    if not number.is_finite() or (number <= 0 if positive else number < 0):
        return None
    return number


def _timestamp(value: Any, fallback: datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return fallback
    if parsed.tzinfo is None:
        return fallback
    return parsed.astimezone(timezone.utc)


async def persist_income_discovery_leads(
    session: AsyncSession,
    *,
    run_id: str,
    leads: list[Mapping[str, Any]],
    now: datetime | None = None,
) -> dict[str, int]:
    """Idempotently upsert bounded discovered leads, preserving human workflow state.

    Repeated sightings refresh public evidence and last-seen metadata. They never
    reset a lead's status or verified-income flag after a person or later workflow
    has advanced it. PostgreSQL and SQLite use atomic conflict handling so parallel
    specialist research cannot create duplicate rows for the same source URL.
    """
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("A workflow run ID is required to persist income leads.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("Income lead persistence time must be timezone-aware.")
    current = current.astimezone(timezone.utc)

    created = 0
    refreshed = 0
    rejected = 0
    for raw in leads[:MAX_INCOME_LEADS_PER_RUN]:
        if not isinstance(raw, Mapping):
            rejected += 1
            continue
        try:
            normalized = normalize_income_lead(
                raw,
                source_name=str(raw.get("source_name") or "public_web_research"),
                discovered_at=_timestamp(raw.get("discovered_at"), current),
            )
            canonical_url = _canonical_source_url(normalized["source_url"])
        except (TypeError, ValueError):
            rejected += 1
            continue

        lead_id = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()
        existing = await session.get(IncomeOpportunityLead, lead_id)
        # Keep a typed, indexed UTC instant for scheduled expiry maintenance.
        # Partial or malformed refreshes cannot erase a previously known deadline.
        expiry_value = normalized.get("expires_at") or (
            existing.expires_at if existing is not None else None
        )
        existing_expiry_at = existing.expires_at_utc if existing is not None else None
        if existing_expiry_at is not None and existing_expiry_at.tzinfo is None:
            # SQLite returns timezone-aware DateTime columns as naive datetimes.
            # This column is normalized to UTC before persistence, so restore UTC
            # only for this trusted database value (never for source input).
            existing_expiry_at = existing_expiry_at.replace(tzinfo=timezone.utc)
        expiry_at = normalized.get("expires_at_utc") or (
            (existing_expiry_at or income_expiry_at(existing.expires_at))
            if existing is not None else income_expiry_at(expiry_value)
        )
        normalized["status"] = (
            "expired" if income_expiry_is_past(expiry_at or expiry_value, now=current) else "discovered"
        )
        payout = _decimal_or_none(normalized.get("gross_payout"))
        hours = _decimal_or_none(normalized.get("estimated_hours"), positive=True)
        capabilities = normalized.get("required_capabilities")
        if not isinstance(capabilities, list):
            capabilities = []
        values = {
            "id": lead_id,
            "name": normalized["name"][:240],
            "category": normalized["category"][:80],
            "source_name": normalized["source_name"][:120],
            "source_url": normalized["source_url"][:2000],
            "evidence_id": str(raw.get("evidence_id") or "")[:120] or None,
            "evidence_title": normalized.get("evidence_title") or "",
            "evidence_excerpt": normalized.get("evidence_excerpt") or "",
            "published_at": normalized.get("published_at"),
            "expires_at": normalized.get("expires_at"),
            "expires_at_utc": expiry_at,
            "gross_payout": payout,
            "payout_currency": normalized.get("payout_currency"),
            "estimated_hours": hours,
            "payment_terms": normalized.get("payment_terms"),
            "payment_timing": normalized.get("payment_timing"),
            "eligibility": normalized.get("eligibility"),
            "location": normalized.get("location"),
            "required_capabilities": capabilities[:20],
            "economics_complete": bool(
                payout is not None and hours is not None and normalized.get("payout_currency")
            ),
            "status": normalized["status"],
            "actual_income_verified": False,
            "first_run_id": run_id,
            "last_run_id": run_id,
            "discovered_at": _timestamp(normalized.get("discovered_at"), current),
            "last_seen_at": current,
            "created_at": current,
            "updated_at": current,
        }

        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            statement = pg_insert(IncomeOpportunityLead).values(**values)
        elif dialect == "sqlite":
            statement = sqlite_insert(IncomeOpportunityLead).values(**values)
        else:
            # The supported production and test databases both have atomic upserts.
            # Do not silently fall back to a race-prone read/insert on unknown dialects.
            raise RuntimeError(f"Income lead persistence is not supported for database dialect '{dialect}'.")

        excluded = statement.excluded
        updates = {
                "source_name": excluded.source_name,
                # A partial search hit must not erase facts/evidence already captured
                # from a prior source response. Non-empty new observations still win.
                "evidence_id": func.coalesce(excluded.evidence_id, IncomeOpportunityLead.evidence_id),
                "evidence_title": func.coalesce(
                    func.nullif(excluded.evidence_title, ""),
                    IncomeOpportunityLead.evidence_title,
                ),
                "evidence_excerpt": func.coalesce(
                    func.nullif(excluded.evidence_excerpt, ""),
                    IncomeOpportunityLead.evidence_excerpt,
                ),
                "published_at": func.coalesce(excluded.published_at, IncomeOpportunityLead.published_at),
                "expires_at": func.coalesce(excluded.expires_at, IncomeOpportunityLead.expires_at),
                "expires_at_utc": func.coalesce(
                    excluded.expires_at_utc, IncomeOpportunityLead.expires_at_utc
                ),
                "gross_payout": excluded.gross_payout if payout is not None else IncomeOpportunityLead.gross_payout,
                "payout_currency": excluded.payout_currency if normalized.get("payout_currency") else IncomeOpportunityLead.payout_currency,
                "estimated_hours": excluded.estimated_hours if hours is not None else IncomeOpportunityLead.estimated_hours,
                "payment_terms": func.coalesce(excluded.payment_terms, IncomeOpportunityLead.payment_terms),
                "payment_timing": func.coalesce(excluded.payment_timing, IncomeOpportunityLead.payment_timing),
                "eligibility": func.coalesce(excluded.eligibility, IncomeOpportunityLead.eligibility),
                "location": func.coalesce(excluded.location, IncomeOpportunityLead.location),
                "required_capabilities": (
                    excluded.required_capabilities
                    if capabilities else IncomeOpportunityLead.required_capabilities
                ),
                "economics_complete": (
                    excluded.economics_complete | IncomeOpportunityLead.economics_complete
                ),
                "last_run_id": excluded.last_run_id,
                "last_seen_at": excluded.last_seen_at,
                "updated_at": excluded.updated_at,
        }
        if normalized["status"] == "expired":
            # An explicit deadline may close an open lead, but must never roll
            # accepted or in-progress work back to an expired research record.
            updates["status"] = case(
                (
                    IncomeOpportunityLead.status.in_(
                        ("discovered", "assessed", "eligible", "applied")
                    ),
                    "expired",
                ),
                else_=IncomeOpportunityLead.status,
            )
        statement = statement.on_conflict_do_update(
            index_elements=[IncomeOpportunityLead.id],
            set_=updates,
        )
        await session.execute(statement)
        if existing is None:
            created += 1
        else:
            refreshed += 1

    return {
        "created": created,
        "refreshed": refreshed,
        "rejected": rejected,
        "processed": created + refreshed,
    }

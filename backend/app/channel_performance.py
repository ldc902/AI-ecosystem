"""Append-only channel experiment snapshots and evidence-labelled comparisons."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import WorkspaceProductChannelPerformanceSnapshot

CHANNEL_IDS = frozenset({
    "search_content", "communities", "marketplaces", "partnerships", "referrals",
    "direct_sales", "paid_acquisition", "integrations", "launch_platforms",
})


class ChannelPerformanceError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def channel_performance_record_matches_task(task: str) -> bool:
    """Require an explicit request to record supplied channel results."""
    normalized = " ".join(str(task or "").lower().split())
    if not normalized:
        return False
    if re.search(
        r"\b(?:don't|do not|never|avoid|without)\b.{0,100}\b(?:record|log|capture|"
        r"channel performance|campaign results|experiment metrics)\b",
        normalized,
    ):
        return False
    action = re.search(r"\b(?:record|log|capture|enter|save|track)\b", normalized)
    subject = re.search(
        r"\b(?:channel (?:performance|experiment|marketing|acquisition) "
        r"(?:results|metrics|data|snapshot)|campaign (?:results|metrics|performance)|"
        r"acquisition (?:results|metrics|performance))\b",
        normalized,
    )
    return bool(action and subject)


def channel_performance_owner_confirmation_matches_task(task: str, metrics: Any) -> bool:
    """Require owner confirmation and labelled metric values in the supplied task text."""
    normalized = re.sub(r"(?<=\d),(?=\d)", "", str(task or "").lower())
    confirmed = bool(re.search(
        r"\bi\s+(?:explicitly\s+)?(?:confirm|attest)\b|"
        r"\bowner[- ]confirmed\b|\bconfirmed by the owner\b|"
        r"\bthe owner confirms?\b|\bthe owner attests?\b",
        normalized,
    ))
    if not confirmed:
        return False

    values = (
        ("impressions?", _value(metrics, "impressions")),
        ("visits?", _value(metrics, "visits")),
        ("qualified[ _]+leads?", _value(metrics, "qualified_leads")),
        ("trials?", _value(metrics, "trials")),
        ("(?:reported[ _]+)?sales", _value(metrics, "reported_sales")),
    )
    checked = 0
    for label, value in values:
        if value is None:
            continue
        checked += 1
        if not re.search(
            rf"\b{label}\b[\s\S]{{0,24}}?\b{int(value)}\b",
            normalized,
        ):
            return False

    spend = _value(metrics, "spend_amount")
    if spend is not None:
        checked += 1
        try:
            amount = format(Decimal(str(spend)).normalize(), "f")
        except (InvalidOperation, TypeError, ValueError):
            return False
        amount_pattern = rf"\bspend\b[\s\S]{{0,24}}?\b{re.escape(amount)}(?:\.0+)?\b"
        if not re.search(amount_pattern, normalized):
            return False
        currency = str(_value(metrics, "spend_currency") or "").lower()
        if not currency or not re.search(rf"\b{re.escape(currency)}\b", normalized):
            return False
    return checked > 0


def _value(record: Any, key: str, default: Any = None) -> Any:
    if isinstance(record, dict):
        return record.get(key, default)
    return getattr(record, key, default)


def _as_utc(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if not isinstance(value, datetime):
        return datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _decimal_text(value: Any) -> str | None:
    if value is None:
        return None
    try:
        return format(Decimal(str(value)), "f")
    except (InvalidOperation, TypeError, ValueError):
        return None


def _ratio(numerator: int | None, denominator: int | None) -> float | None:
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round(numerator / denominator, 6)


def _money_per_count(amount: Any, count: int | None) -> str | None:
    if amount is None or count is None or count <= 0:
        return None
    try:
        result = (Decimal(str(amount)) / Decimal(count)).quantize(Decimal("0.000001"))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return format(result, "f")


def summarize_channel_performance(records: list[Any], *, plan_id: str) -> dict[str, Any]:
    """Compare latest cumulative owner-attested snapshots without adding snapshots together."""
    scoped = [
        item for item in records
        if _value(item, "plan_id") == plan_id
        and _value(item, "channel_id") in CHANNEL_IDS
    ]
    by_channel: dict[str, list[Any]] = {}
    for item in scoped:
        by_channel.setdefault(str(_value(item, "channel_id")), []).append(item)

    channels: list[dict[str, Any]] = []
    comparable_costs: list[tuple[Decimal, str, str]] = []
    for channel_id in sorted(by_channel):
        history = sorted(
            by_channel[channel_id],
            key=lambda item: (
                _as_utc(_value(item, "observed_at")),
                _as_utc(_value(item, "recorded_at")),
                str(_value(item, "id", "")),
            ),
            reverse=True,
        )
        latest = history[0]
        raw_impressions = _value(latest, "impressions")
        impressions = None if raw_impressions is None else int(raw_impressions)
        raw_visits = _value(latest, "visits")
        visits = None if raw_visits is None else int(raw_visits)
        raw_qualified_leads = _value(latest, "qualified_leads")
        qualified_leads = None if raw_qualified_leads is None else int(raw_qualified_leads)
        raw_trials = _value(latest, "trials")
        trials = None if raw_trials is None else int(raw_trials)
        raw_reported_sales = _value(latest, "reported_sales")
        reported_sales = None if raw_reported_sales is None else int(raw_reported_sales)
        spend = _value(latest, "spend_amount")
        currency = _value(latest, "spend_currency")
        cost_per_lead = _money_per_count(spend, qualified_leads)
        reported_cost_per_sale = _money_per_count(spend, reported_sales)
        if cost_per_lead is not None and currency:
            comparable_costs.append((Decimal(cost_per_lead), channel_id, str(currency)))

        channels.append({
            "channel_id": channel_id,
            "latest_snapshot_id": _value(latest, "id"),
            "latest_observed_at": _as_utc(_value(latest, "observed_at")).isoformat(),
            "history_snapshot_count": len(history),
            "cumulative_metrics": {
                "impressions": impressions,
                "visits": visits,
                "qualified_leads": qualified_leads,
                "trials": trials,
                "reported_sales": reported_sales,
            },
            "rates": {
                "visit_per_impression": _ratio(visits, impressions),
                "qualified_lead_per_visit": _ratio(qualified_leads, visits),
                "trial_per_qualified_lead": _ratio(trials, qualified_leads),
                "reported_sale_per_qualified_lead": _ratio(reported_sales, qualified_leads),
            },
            "owner_reported_spend": {
                "amount": _decimal_text(spend),
                "currency": currency,
                "cost_per_qualified_lead": cost_per_lead,
                "reported_cost_per_sale": reported_cost_per_sale,
            },
            "evidence": {
                "source": _value(latest, "event_source", "owner_attestation"),
                "owner_confirmed": bool(_value(latest, "owner_confirmed", False)),
                "independently_verified": False,
                "reported_sales_are_verified": False,
            },
        })

    currencies = {currency for _, _, currency in comparable_costs}
    leader = None
    if len(comparable_costs) >= 2 and len(currencies) == 1:
        amount, channel_id, currency = min(comparable_costs, key=lambda item: (item[0], item[1]))
        leader = {
            "channel_id": channel_id,
            "cost_per_qualified_lead": format(amount, "f"),
            "currency": currency,
            "basis": "lowest owner-reported spend per qualified lead among channels with comparable currency data",
        }

    return {
        "plan_id": plan_id,
        "channel_count": len(channels),
        "snapshot_count": len(scoped),
        "comparison_basis": "latest cumulative snapshot per channel; snapshots are never summed",
        "channels": channels,
        "lowest_reported_cost_per_qualified_lead": leader,
        "interpretation_guardrails": {
            "metrics_source": "owner_attestation",
            "spend_independently_verified": False,
            "reported_sales_independently_verified": False,
            "cash_revenue_verified": False,
            "cash_revenue_source": "Use the trusted income ledger and reconciled provider receipts; this report does not establish cash received.",
            "scale_or_stop_decision": "Not automatic. Set a minimum sample and economic threshold from verified unit economics before scaling or stopping a channel.",
        },
    }


def selected_plan_channel_ids(product: Any, plan_id: str) -> set[str]:
    """Return channels only from a real plan stored in this product's private files."""
    if not re.fullmatch(r"[0-9a-f]{16}", str(plan_id or "")):
        raise ChannelPerformanceError("plan_id must identify a valid 16-character go-to-market plan.")
    path = f"go-to-market/plans/{plan_id}/channel-experiments.json"
    content = (getattr(product, "files", None) or {}).get(path)
    if not isinstance(content, str):
        raise ChannelPerformanceError("The requested go-to-market plan does not exist in this product.", 409)
    try:
        plan = json.loads(content)
    except (TypeError, ValueError) as exc:
        raise ChannelPerformanceError("The stored go-to-market plan is not valid JSON.", 409) from exc
    if (
        not isinstance(plan, dict)
        or plan.get("plan_id") != plan_id
        or plan.get("product_id") != getattr(product, "id", None)
        or not isinstance(plan.get("channels"), list)
    ):
        raise ChannelPerformanceError("The stored go-to-market plan is incomplete or does not belong to this product.", 409)
    return {
        str(item.get("channel_id"))
        for item in plan["channels"]
        if isinstance(item, dict) and item.get("channel_id") in CHANNEL_IDS
    }


def _same_snapshot(existing: Any, payload: Any, product_id: str) -> bool:
    fields = (
        "plan_id", "measurement_reference", "channel_id", "impressions", "visits",
        "qualified_leads", "trials", "reported_sales", "spend_amount", "spend_currency",
        "evidence_note", "evidence_url",
    )
    if _value(existing, "product_id") != product_id:
        return False
    for field in fields:
        left = _value(existing, field)
        right = _value(payload, field)
        if field == "spend_amount" and left is not None and right is not None:
            try:
                if Decimal(str(left)) != Decimal(str(right)):
                    return False
            except InvalidOperation:
                return False
        elif left != right:
            return False
    return _as_utc(_value(existing, "observed_at")) == _as_utc(_value(payload, "observed_at"))


async def append_channel_performance_snapshot(session: Any, product: Any, payload: Any):
    """Append an idempotent, owner-attested cumulative measurement snapshot."""
    if not getattr(product, "created_by_agent_id", None):
        raise ChannelPerformanceError(
            "Channel performance records require a product assigned to an agent's private workspace.",
            409,
        )
    if _value(payload, "owner_confirmed") is not True:
        raise ChannelPerformanceError("Explicit owner confirmation is required to record performance data.")
    available_channels = selected_plan_channel_ids(product, _value(payload, "plan_id"))
    channel_id = str(_value(payload, "channel_id") or "")
    if channel_id not in available_channels:
        raise ChannelPerformanceError("The selected channel is not part of the referenced go-to-market plan.")

    statement = select(WorkspaceProductChannelPerformanceSnapshot).where(
        WorkspaceProductChannelPerformanceSnapshot.product_id == product.id,
        WorkspaceProductChannelPerformanceSnapshot.measurement_reference == payload.measurement_reference,
    )
    existing = await session.scalar(statement)
    if existing is not None:
        if _same_snapshot(existing, payload, product.id):
            return existing, False
        raise ChannelPerformanceError(
            "This measurement_reference already exists with different data; append a new reference instead.",
            409,
        )

    snapshot = WorkspaceProductChannelPerformanceSnapshot(
        product_id=product.id,
        plan_id=payload.plan_id,
        measurement_reference=payload.measurement_reference,
        channel_id=payload.channel_id,
        observed_at=payload.observed_at,
        impressions=payload.impressions,
        visits=payload.visits,
        qualified_leads=payload.qualified_leads,
        trials=payload.trials,
        reported_sales=payload.reported_sales,
        spend_amount=payload.spend_amount,
        spend_currency=payload.spend_currency,
        evidence_note=payload.evidence_note,
        evidence_url=payload.evidence_url,
        owner_confirmed=True,
        event_source="owner_attestation",
    )
    session.add(snapshot)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raced = await session.scalar(statement)
        if raced is not None and _same_snapshot(raced, payload, product.id):
            return raced, False
        raise ChannelPerformanceError("The channel performance snapshot conflicts with an existing record.", 409)
    await session.refresh(snapshot)
    return snapshot, True

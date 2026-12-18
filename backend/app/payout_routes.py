"""Evidence-based international payout route catalog.

The catalog records public capability claims as candidates, not live integrations.
Provider coverage and recipient eligibility must be re-confirmed before use.
"""
from __future__ import annotations

from typing import Any


ROUTE_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "provider": "Nium",
        "provider_product": "Visa Direct card payout",
        "rail": "visa_direct_card",
        "destination_country": "VN",
        "destination_currency": "VND",
        "public_country_support": "documented",
        "public_rail_support": "documented",
        "issuer_specific_support": "unverified",
        "physical_card_support": "unverified",
        "virtual_card_support": "unverified",
        "provider_onboarding_required": True,
        "visa_approval_required": True,
        "live_integration": False,
        "source_url": "https://atlas.nium.com/country/vietnam",
        "notes": (
            "Public documentation lists Visa as a Vietnam payout network and says "
            "additional Visa approval is required. Some issuing banks may not allow "
            "the route. Confirm MB and the exact card product with the provider."
        ),
    },
    {
        "provider": "Nuvei",
        "provider_product": "Visa Direct to Account",
        "rail": "visa_direct_account",
        "destination_country": "VN",
        "destination_currency": "VND",
        "public_country_support": "documented",
        "public_rail_support": "documented",
        "issuer_specific_support": "not_applicable_to_card_rail",
        "physical_card_support": "not_applicable",
        "virtual_card_support": "not_applicable",
        "provider_onboarding_required": True,
        "visa_approval_required": True,
        "live_integration": False,
        "source_url": "https://docs.nuvei.com/documentation/global-guides/visa-direct-to-account/",
        "notes": (
            "This is a bank-account payout route, not a card-number payout. "
            "Confirm MB account reachability, beneficiary requirements, fees, and "
            "settlement details with Nuvei."
        ),
    },
)


def list_vietnam_payout_route_candidates() -> list[dict[str, Any]]:
    """Return defensive copies of documented candidates for Vietnam."""
    return [dict(route) for route in ROUTE_CATALOG]


def assess_vietnam_payout_route(
    route: dict[str, Any],
    *,
    destination_rail: str,
    issuer_confirmed: bool = False,
    provider_contract_active: bool = False,
    provider_country_enabled: bool = False,
    provider_product_enabled: bool = False,
    recipient_kyc_complete: bool = False,
) -> dict[str, Any]:
    """Fail closed; public country coverage alone never makes a route usable."""
    reasons: list[str] = []
    if route.get("destination_country") != "VN":
        reasons.append("destination_country_not_supported")
    if route.get("rail") != destination_rail:
        reasons.append("payout_rail_mismatch")
    if not provider_contract_active:
        reasons.append("provider_contract_not_active")
    if not provider_country_enabled:
        reasons.append("provider_country_enablement_unconfirmed")
    if not provider_product_enabled:
        reasons.append("provider_product_enablement_unconfirmed")
    if not recipient_kyc_complete:
        reasons.append("recipient_kyc_not_confirmed")
    if route.get("rail") == "visa_direct_card" and not issuer_confirmed:
        reasons.append("mb_issuer_and_card_eligibility_unconfirmed")
    if route.get("rail") == "visa_direct_account" and not issuer_confirmed:
        reasons.append("mb_account_receiving_details_unconfirmed")

    return {
        "provider": route.get("provider"),
        "rail": route.get("rail"),
        "eligible": not reasons,
        "reasons": reasons,
        "transfer_authorized": False,
        "live_integration": bool(route.get("live_integration")),
    }

def select_any_verified_vietnam_payout_route(
    assessments: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Choose the first fully eligible route when the owner accepts any rail."""
    for assessment in assessments:
        if assessment.get("eligible") is True:
            return {
                "provider": assessment.get("provider"),
                "rail": assessment.get("rail"),
                "selected": True,
                "transfer_authorized": False,
                "requires_owner_approval_before_transfer": True,
            }
    return None


from app.payout_routes import (
    assess_vietnam_payout_route,
    list_vietnam_payout_route_candidates,
)


def test_catalog_separates_card_and_bank_account_rails():
    routes = list_vietnam_payout_route_candidates()
    by_provider = {route["provider"]: route for route in routes}
    assert by_provider["Nium"]["rail"] == "visa_direct_card"
    assert by_provider["Nuvei"]["rail"] == "visa_direct_account"
    assert all(route["live_integration"] is False for route in routes)


def test_nium_card_route_is_not_eligible_without_issuer_confirmation():
    route = next(item for item in list_vietnam_payout_route_candidates() if item["provider"] == "Nium")
    result = assess_vietnam_payout_route(
        route, destination_rail="visa_direct_card",
        provider_contract_active=True, provider_country_enabled=True,
        provider_product_enabled=True, recipient_kyc_complete=True,
    )
    assert result["eligible"] is False
    assert "mb_issuer_and_card_eligibility_unconfirmed" in result["reasons"]
    assert result["transfer_authorized"] is False


def test_nuvei_account_route_cannot_be_used_as_card_payout():
    route = next(item for item in list_vietnam_payout_route_candidates() if item["provider"] == "Nuvei")
    result = assess_vietnam_payout_route(
        route, destination_rail="visa_direct_card", issuer_confirmed=True,
        provider_contract_active=True, provider_country_enabled=True,
        provider_product_enabled=True, recipient_kyc_complete=True,
    )
    assert result["eligible"] is False
    assert "payout_rail_mismatch" in result["reasons"]


def test_route_requires_all_operational_approvals():
    route = next(item for item in list_vietnam_payout_route_candidates() if item["provider"] == "Nuvei")
    result = assess_vietnam_payout_route(
        route, destination_rail="visa_direct_account", issuer_confirmed=True,
        provider_contract_active=True, provider_country_enabled=True,
        provider_product_enabled=True, recipient_kyc_complete=True,
    )
    assert result["eligible"] is True
    assert result["transfer_authorized"] is False


def test_any_supported_destination_selects_only_a_fully_eligible_route():
    from app.payout_routes import select_any_verified_vietnam_payout_route

    selected = select_any_verified_vietnam_payout_route([
        {"provider": "Nium", "rail": "visa_direct_card", "eligible": False},
        {"provider": "Nuvei", "rail": "visa_direct_account", "eligible": True},
    ])
    assert selected["provider"] == "Nuvei"
    assert selected["rail"] == "visa_direct_account"
    assert selected["transfer_authorized"] is False


def test_any_supported_destination_returns_none_when_no_route_is_verified():
    from app.payout_routes import select_any_verified_vietnam_payout_route

    assert select_any_verified_vietnam_payout_route([
        {"provider": "Nium", "rail": "visa_direct_card", "eligible": False},
    ]) is None


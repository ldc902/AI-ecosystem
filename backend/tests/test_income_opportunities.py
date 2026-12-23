import pytest

from app.income_opportunities import (
    INCOME_ACTIVITY_CATEGORIES,
    INCOME_DISCOVERY_PRINCIPLES,
    build_income_discovery_contract,
    build_revenue_strategy_contract,
    classify_income_activity_categories,
    is_income_related_task,
    evaluate_income_opportunity,
)


def test_income_discovery_includes_work_not_only_business_ownership():
    contract = build_income_discovery_contract(
        "Find remote jobs, freelance contracts, paid research studies and licensing royalties."
    )
    assert "not limited to business ownership" in contract
    assert "employment" in contract
    assert "freelance_and_contracts" in contract
    assert "research_and_data" in contract
    assert "licensing_and_intellectual_property" in contract
    assert "not an allowlist" in contract
    assert "actual income verified" in contract.lower()
    assert "international market" in contract.lower()
    assert "home-country domestic" in contract
    assert "payout countries" in contract.lower()


def test_income_categories_are_broad_and_deterministic():
    categories = classify_income_activity_categories(
        "Find a bug bounty, build software, sell a digital product and earn affiliate revenue."
    )
    assert categories == [
        "paid_tasks_and_bounties",
        "digital_products_and_software",
        "affiliate_and_referrals",
    ]
    assert len(INCOME_ACTIVITY_CATEGORIES) >= 12


def test_opportunity_estimate_accounts_for_probability_cost_fees_and_risk():
    result = evaluate_income_opportunity({
        "name": "Freelance contract",
        "category": "freelance",
        "gross_payout": 1000,
        "success_probability": 0.8,
        "direct_cost": 100,
        "platform_fees": 50,
        "estimated_hours": 10,
        "payment_reliability": 0.9,
        "execution_feasibility": 0.8,
        "downside_risk": 0.2,
    })
    assert result["expected_gross"] == 800
    assert result["estimated_net_before_tax"] == 650
    assert result["risk_adjusted_net_estimate"] == 468
    assert result["risk_adjusted_hourly_estimate"] == 46.8
    assert result["eligible_for_consideration"] is True
    assert result["actual_income_verified"] is False
    assert result["score_is_not_authorization"] is True


def test_unlawful_or_platform_noncompliant_opportunities_are_ineligible():
    result = evaluate_income_opportunity({
        "gross_payout": 500,
        "estimated_hours": 5,
        "lawful": False,
    })
    assert result["compliant"] is False
    assert result["feasible"] is False
    assert result["eligible_for_consideration"] is False


@pytest.mark.parametrize(
    "payload",
    [
        {"gross_payout": -1, "estimated_hours": 1},
        {"gross_payout": 10, "estimated_hours": 0},
        {"gross_payout": 10, "estimated_hours": 1, "success_probability": 1.1},
        {"gross_payout": True, "estimated_hours": 1},
        {"gross_payout": 10, "estimated_hours": 1, "direct_cost": -1},
    ],
)
def test_invalid_opportunity_inputs_fail_closed(payload):
    with pytest.raises(ValueError):
        evaluate_income_opportunity(payload)


def test_contract_does_not_claim_score_proves_realized_income():
    contract = build_income_discovery_contract("Earn money in any lawful way.")
    assert "cash actually received" in contract
    assert "not authorization" in contract
    assert "Diversified revenue strategy" in contract
    assert "3–5 materially different revenue models" in contract
    assert "verified net profit" in contract
    assert len(INCOME_DISCOVERY_PRINCIPLES) >= 7


def test_revenue_strategy_contract_compares_independent_business_models():
    contract = build_revenue_strategy_contract("Build a business that can generate recurring income.")
    for phrase in (
        "Software and SaaS",
        "Digital products and intellectual property",
        "Productized services",
        "Commerce and distribution",
        "Marketplace and brokerage",
        "Partnerships, affiliates, content, and licensing",
        "buyer/user",
        "source-backed demand evidence",
        "contribution margin",
        "validation experiment",
        "Unknown inputs remain unknown",
        "verified net profit",
    ):
        assert phrase in contract
    assert "Employment and paid contracts" not in contract


def test_revenue_strategy_includes_employment_only_when_task_requests_paid_work():
    contract = build_revenue_strategy_contract("Find paid jobs and remote contract work.")
    assert "Employment and paid contracts" in contract
    assert "owning or building a business" in contract


@pytest.mark.parametrize(
    "task",
    [
        "Let's make money",
        "Earn money in any lawful way",
        "Find a side hustle or extra income opportunity.",
        "Build and monetize a software product.",
    ],
)
def test_broad_income_goal_can_be_treated_as_business_building(task):
    from app.income_opportunities import is_business_building_income_task

    assert is_business_building_income_task(task) is True


@pytest.mark.parametrize(
    "task",
    [
        "Find remote jobs.",
        "Find paid work without starting a business.",
        "Find paid tasks and microtasks.",
        "Find freelance contracts and paid research tasks.",
        "Find microtasks and paid testing opportunities.",
    ],
)
def test_explicit_paid_work_goal_is_not_a_business_product_build_request(task):
    from app.income_opportunities import is_business_building_income_task

    assert is_business_building_income_task(task) is False


def test_business_building_contract_requires_a_real_private_validation_deliverable():
    contract = build_revenue_strategy_contract("Let's make money")
    for phrase in (
        "Tangible business-building deliverable",
        "runnable narrow prototype or demo",
        "sample deliverable",
        "NEW private validation bundle",
        "no-spend validation plan",
        "do not revise an existing product",
        "Do not publish, contact buyers or suppliers",
    ):
        assert phrase in contract


def test_paid_work_contract_does_not_force_an_unrelated_business_product():
    contract = build_revenue_strategy_contract("Find paid jobs and remote contract work.")
    assert "do not create an unrelated speculative" in contract
    assert "NEW private validation bundle" not in contract


def test_paid_work_without_job_word_does_not_force_business_product_creation():
    contract = build_revenue_strategy_contract("Find paid work without starting a business.")
    assert "do not create an unrelated speculative" in contract
    assert "NEW private validation bundle" not in contract



@pytest.mark.parametrize(
    "task",
    [
        "Find a side hustle or extra income opportunity.",
        "Find paid opportunities I can complete remotely.",
    ],
)
def test_income_intent_detects_more_everyday_work_and_side_income_phrases(task):
    assert is_income_related_task(task)


def test_income_intent_detects_english_non_business_goals():
    assert is_income_related_task("Find paid work without starting a business.")
    assert is_income_related_task("I want to start a SaaS business.")
    assert is_income_related_task("Find business ideas I can launch with a digital product.")
    assert is_income_related_task("Build and monetize a software product.")
    assert not is_income_related_task("Explain how photosynthesis works.")

@pytest.mark.parametrize(
    "value",
    [float("nan"), float("inf"), float("-inf"), 10**10000],
    ids=["nan", "positive-infinity", "negative-infinity", "integer-overflow"],
)
def test_opportunity_estimate_rejects_non_finite_or_unrepresentable_inputs(value):
    with pytest.raises(ValueError, match="finite, representable"):
        evaluate_income_opportunity({
            "gross_payout": value,
            "estimated_hours": 1,
        })


def test_opportunity_estimate_rejects_overflow_in_derived_metrics():
    with pytest.raises(ValueError, match="outside the supported finite numeric range"):
        evaluate_income_opportunity({
            "gross_payout": 1e308,
            "estimated_hours": 1e-308,
            "success_probability": 1,
            "payment_reliability": 1,
            "execution_feasibility": 1,
            "downside_risk": 0,
        })




def test_income_intent_does_not_confuse_documentary_title_with_income_request():
    assert is_income_related_task("Let's make money")
    assert not is_income_related_task("Summarize the documentary Let's Make Money")
    assert not is_income_related_task("Who directed the film Let's Make Money?")


def test_income_intent_does_not_treat_general_product_or_investment_work_as_income_goal():
    task = (
        "Build a website and multiplayer game, connect an email plugin integration, "
        "create launch videos, and evaluate the investment."
    )
    assert not is_income_related_task(task)
    assert not is_income_related_task("Analyze the income statement and revenue dashboard.")
    assert not is_income_related_task("Review the project's profit margin and investment.")
    assert not is_income_related_task("Build a background job scheduler and queue.")
    assert not is_income_related_task("Create a revenue growth dashboard.")
    assert is_income_related_task("Find jobs in the film production industry.")
    assert is_income_related_task("Review salary income from a film production job.")
    assert is_income_related_task("Compare dividend income and rental income opportunities.")


def test_income_research_query_anchors_short_goals_to_actionable_opportunities():
    from app.income_opportunities import build_income_research_query

    query = build_income_research_query("Let's make money", "Let's make money")
    assert "User income goal: Let's make money" in query
    assert "business and revenue opportunities" in query
    assert "Do not default to" in query
    assert "remote jobs" not in query
    assert "software or SaaS" in query
    assert "commerce and distribution" in query
    assert "buyer and demand evidence" in query
    assert "payout availability" in query

    documentary_drift = build_income_research_query(
        "Let's make money",
        "Let's Make Money documentary awards, director and financial system",
    )
    assert "Research direction:" not in documentary_drift
    assert "documentary awards" not in documentary_drift

    relevant_film_jobs = build_income_research_query(
        "Let's make money",
        "Remote jobs in film production with salary and applicant eligibility",
    )
    assert "Research direction: Remote jobs in film production" in relevant_film_jobs
    assert "explicitly requested employment" in relevant_film_jobs


@pytest.mark.parametrize(
    "assessment, expected_status, expected_reason",
    [
        (
            {"source_verified": True, "payout_method": "Payoneer", "payout_currency": "USD", "upfront_cost": 0},
            "compatible",
            "zero_upfront_cost",
        ),
        (
            {"source_verified": True, "payout_method": "Direct bank transfer", "payout_currency": "EUR", "upfront_cost": 0},
            "compatible",
            "zero_upfront_cost",
        ),
        (
            {"source_verified": True, "payout_method": "USDC to Solana wallet", "payout_currency": "USDC", "requires_crypto_wallet": True, "requires_network_gas": True, "upfront_cost": 0},
            "incompatible",
            "crypto_or_network_wallet_payout_not_supported",
        ),
        (
            {"source_verified": True, "payout_method": "Payoneer", "payout_currency": "USD", "upfront_cost": 5},
            "incompatible",
            "upfront_payment_required",
        ),
        (
            {"source_verified": True, "payout_method": "PayPal", "payout_currency": "USD", "upfront_cost": 0},
            "incompatible",
            "payout_method_not_in_owner_supported_routes",
        ),
        (
            {"source_verified": True, "payout_method": "Payoneer", "payout_currency": "USD"},
            "unknown",
            "upfront_cost_not_verified",
        ),
        (
            {"source_verified": False, "payout_method": "Payoneer", "payout_currency": "USD", "upfront_cost": 0},
            "unknown",
            "source_terms_not_verified",
        ),
        (
            {"source_verified": True, "payout_currency": "USDC", "upfront_cost": 0},
            "incompatible",
            "crypto_or_network_wallet_payout_not_supported",
        ),
    ],
)
def test_payout_compatibility_fails_closed_on_unknown_crypto_and_upfront_costs(
    assessment, expected_status, expected_reason
):
    from app.income_opportunities import evaluate_payout_compatibility

    result = evaluate_payout_compatibility(assessment)
    assert result["status"] == expected_status
    assert expected_reason in result["reasons"]
    assert result["actual_income_verified"] is False
    assert result["recommended_for_owner"] is (expected_status == "compatible")


@pytest.mark.parametrize("upfront_cost", [-1, float("nan"), float("inf"), True])
def test_payout_compatibility_rejects_invalid_upfront_cost(upfront_cost):
    from app.income_opportunities import evaluate_payout_compatibility

    with pytest.raises(ValueError):
        evaluate_payout_compatibility({
            "source_verified": True,
            "payout_method": "Payoneer",
            "upfront_cost": upfront_cost,
        })

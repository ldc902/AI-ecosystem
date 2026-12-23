import re

import pytest

from app.financial_analysis import (
    analyze_affiliate_campaign_performance,
    analyze_affiliate_marketing_economics,
    analyze_business_unit_economics,
    evaluate_business_models,
    analyze_investment_case,
    analyze_investment_sensitivity,
    compare_investment_scenarios,
)


def test_investment_case_returns_core_cash_flow_metrics():
    result = analyze_investment_case({
        "initial_investment": 100,
        "cash_flows": [60, 60],
        "discount_rate": 0.1,
        "currency": "usd",
    })

    assert result["status"] == "modeled"
    assert result["currency"] == "USD"
    assert result["periods"] == 2
    metrics = result["metrics"]
    assert metrics["npv"] == pytest.approx(4.1322314)
    assert metrics["irr_per_period"] == pytest.approx(0.1306623863)
    assert metrics["irr_status"] == "unique_detected"
    assert metrics["roi_percent"] == pytest.approx(20.0)
    assert metrics["net_profit"] == pytest.approx(20.0)
    assert metrics["undiscounted_payback_period"] == pytest.approx(1.66666667)
    assert metrics["discounted_payback_period"] == pytest.approx(1.91666667)


def test_investment_case_rejects_roi_that_cannot_be_represented_as_a_finite_number():
    with pytest.raises(ValueError, match="derived ROI exceeds the supported finite numeric range"):
        analyze_investment_case({
            "initial_investment": 1e-308,
            "cash_flows": [1e15],
            "discount_rate": 0.1,
        })


def test_investment_case_rejects_non_string_currency_label():
    with pytest.raises(ValueError, match="currency must be a short alphanumeric label"):
        analyze_investment_case({
            "initial_investment": 100,
            "cash_flows": [120],
            "discount_rate": 0.1,
            "currency": 123,
        })


def test_investment_case_handles_full_sixty_period_horizon_without_irr_underflow():
    cash_flows = [0] * 59 + [200]
    result = analyze_investment_case({
        "initial_investment": 100,
        "cash_flows": cash_flows,
        "discount_rate": 0.1,
    })

    metrics = result["metrics"]
    assert result["periods"] == 60
    assert metrics["irr_status"] == "unique_detected"
    assert metrics["irr_per_period"] == pytest.approx(2 ** (1 / 60) - 1, abs=1e-8)
    assert metrics["irr_search_rate_bounds_per_period"] == {
        "minimum": -0.99,
        "maximum": 9999.0,
    }


def test_investment_case_supports_the_documented_negative_ninety_nine_percent_rate_floor():
    result = analyze_investment_case({
        "initial_investment": 100,
        "cash_flows": [110],
        "discount_rate": -0.99,
    })

    assert result["metrics"]["npv"] == pytest.approx(10900.0)
    assert result["metrics"]["irr_status"] == "unique_detected"


def test_investment_case_reports_multiple_irr_candidates_instead_of_choosing_one():
    result = analyze_investment_case({
        "initial_investment": 100,
        "cash_flows": [230, -132],
        "discount_rate": 0.1,
    })

    assert result["metrics"]["irr_status"] == "multiple_detected"
    assert result["metrics"]["irr_per_period"] is None
    assert result["metrics"]["irr_candidates_per_period"] == pytest.approx([0.1, 0.2])


def test_investment_case_reports_no_irr_when_cash_flows_never_recover_outlay():
    result = analyze_investment_case({
        "initial_investment": 100,
        "cash_flows": [-10, -20, -30],
        "discount_rate": 0.1,
    })

    assert result["metrics"]["irr_status"] == "no_sign_change_root_detected"
    assert result["metrics"]["irr_candidates_per_period"] == []
    assert result["metrics"]["undiscounted_payback_period"] is None
    assert result["metrics"]["discounted_payback_period"] is None


@pytest.mark.parametrize(
    "arguments, message",
    [
        (
            {"initial_investment": True, "cash_flows": [10], "discount_rate": 0.1},
            "initial_investment must be a finite number",
        ),
        (
            {"initial_investment": 0, "cash_flows": [10], "discount_rate": 0.1},
            "initial_investment must be greater than zero",
        ),
        (
            {"initial_investment": 100, "cash_flows": [], "discount_rate": 0.1},
            "cash_flows must contain",
        ),
        (
            {"initial_investment": 100, "cash_flows": [10], "discount_rate": -1},
            "discount_rate must be between",
        ),
        (
            {"initial_investment": 100, "cash_flows": [float("nan")], "discount_rate": 0.1},
            "cash_flows[0] must be a finite number",
        ),
        (
            {"initial_investment": 100, "cash_flows": [10], "discount_rate": 0.1, "currency": "USD$"},
            "currency must be a short alphanumeric label",
        ),
    ],
)
def test_investment_case_rejects_invalid_or_ambiguous_inputs(arguments, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        analyze_investment_case(arguments)



def test_investment_sensitivity_returns_sorted_npv_and_payback_points():
    result = analyze_investment_sensitivity({
        "initial_investment": 100,
        "cash_flows": [60, 60],
        "discount_rates": [0.2, 0.05, 0.1],
        "currency": "USD",
    })

    assert result["status"] == "sensitivity_analyzed"
    assert result["currency"] == "USD"
    assert result["periods"] == 2
    assert result["irr_status"] == "unique_detected"
    assert result["irr_per_period"] == pytest.approx(0.1306623863)
    points = result["points"]
    assert [point["discount_rate_per_period"] for point in points] == [0.05, 0.1, 0.2]
    assert [point["npv"] for point in points] == sorted(
        [point["npv"] for point in points],
        reverse=True,
    )
    assert points[0]["npv"] == pytest.approx(11.56462585)
    assert points[1]["npv"] == pytest.approx(4.1322314)
    assert points[2]["npv"] == pytest.approx(-8.33333333)
    assert all(point["discounted_payback_period"] is not None for point in points[:2])
    assert points[2]["discounted_payback_period"] is None
    assert "not a forecast" in result["interpretation"]


@pytest.mark.parametrize(
    "discount_rates, message",
    [
        ([0.1], "discount_rates must contain 2-20"),
        ([0.1, 0.1], "discount_rates must be unique"),
        ([-1, 0.1], "Each discount rate must be between"),
        ([0.1, float("inf")], "discount_rates[1] must be a finite number"),
        ([0.1] * 21, "discount_rates must contain 2-20"),
    ],
)
def test_investment_sensitivity_rejects_invalid_rate_grids(discount_rates, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        analyze_investment_sensitivity({
            "initial_investment": 100,
            "cash_flows": [60, 60],
            "discount_rates": discount_rates,
        })


def test_investment_scenario_comparison_ranks_cases_on_a_common_basis():
    result = compare_investment_scenarios({
        "discount_rate": 0.1,
        "currency": "USD",
        "scenarios": [
            {
                "name": "Base case",
                "initial_investment": 100,
                "cash_flows": [60, 60],
            },
            {
                "name": "Expansion case",
                "initial_investment": 100,
                "cash_flows": [70, 70],
            },
        ],
    })

    assert result["status"] == "compared"
    assert result["currency"] == "USD"
    assert result["periods"] == 2
    assert result["cases"][0]["metrics"]["npv"] == pytest.approx(4.1322314)
    assert [
        (item["rank"], item["name"])
        for item in result["ranked_by_npv"]
    ] == [(1, "Expansion case"), (2, "Base case")]
    assert result["ranked_by_npv"][0]["npv"] == pytest.approx(21.48760331)
    assert result["ranked_by_npv"][1]["npv"] == pytest.approx(4.1322314)
    assert "not an investment recommendation" in result["comparison_basis"]


def test_scenario_ranking_keeps_equal_npv_cases_tied():
    result = compare_investment_scenarios({
        "discount_rate": 0.1,
        "scenarios": [
            {"name": "Base A", "initial_investment": 100, "cash_flows": [60, 60]},
            {"name": "Base B", "initial_investment": 100, "cash_flows": [60, 60]},
            {"name": "Conservative", "initial_investment": 100, "cash_flows": [50, 50]},
        ],
    })

    assert [
        (item["rank"], item["name"])
        for item in result["ranked_by_npv"]
    ] == [
        (1, "Base A"),
        (1, "Base B"),
        (3, "Conservative"),
    ]


@pytest.mark.parametrize(
    "arguments, message",
    [
        (
            {
                "discount_rate": 0.1,
                "scenarios": [{
                    "name": "Only case",
                    "initial_investment": 100,
                    "cash_flows": [120],
                }],
            },
            "scenarios must contain 2-8",
        ),
        (
            {
                "discount_rate": 0.1,
                "scenarios": [
                    {"name": "Base", "initial_investment": 100, "cash_flows": [120]},
                    {"name": "base", "initial_investment": 110, "cash_flows": [130]},
                ],
            },
            "Scenario names must be unique",
        ),
        (
            {
                "discount_rate": 0.1,
                "scenarios": [
                    {"name": "One", "initial_investment": 100, "cash_flows": [120]},
                    {"name": "Two", "initial_investment": 100, "cash_flows": [60, 60]},
                ],
            },
            "same number of evenly spaced periods",
        ),
        (
            {
                "discount_rate": 0.1,
                "currency": {},
                "scenarios": [
                    {"name": "One", "initial_investment": 100, "cash_flows": [120]},
                    {"name": "Two", "initial_investment": 100, "cash_flows": [130]},
                ],
            },
            "currency must be a short alphanumeric label",
        ),
    ],
)
def test_investment_scenario_comparison_rejects_incomparable_inputs(arguments, message):
    with pytest.raises(ValueError, match=message):
        compare_investment_scenarios(arguments)



def test_business_unit_economics_calculates_margin_break_even_and_customer_value():
    result = analyze_business_unit_economics({
        "price_per_unit": 50,
        "variable_cost_per_unit": 20,
        "fixed_cost_per_period": 900,
        "units_sold_per_period": 40,
        "units_per_customer_per_period": 2,
        "customer_acquisition_cost": 60,
        "customer_lifetime_periods": 12,
        "currency": "usd",
    })

    assert result["status"] == "modeled"
    assert result["currency"] == "USD"
    assert result["unit_economics"]["contribution_margin_per_unit"] == 30
    assert result["unit_economics"]["contribution_margin_percent"] == 60
    period = result["period_economics"]
    assert period["revenue"] == 2000
    assert period["variable_costs"] == 800
    assert period["gross_profit"] == 1200
    assert period["operating_profit"] == 300
    assert period["operating_profit_margin_percent"] == 15
    assert period["break_even_units"] == 30
    assert period["break_even_revenue"] == 1500
    assert period["break_even_reached"] is True

    customer = result["customer_economics"]
    assert customer["contribution_per_customer_per_period"] == 60
    assert customer["acquisition_payback_periods"] == 1
    assert customer["estimated_lifetime_gross_profit"] == 720
    assert customer["ltv_to_cac_ratio"] == 12


def test_business_unit_economics_handles_unprofitable_units_and_unreachable_break_even():
    result = analyze_business_unit_economics({
        "price_per_unit": 10,
        "variable_cost_per_unit": 12,
        "fixed_cost_per_period": 100,
        "units_sold_per_period": 50,
        "customer_acquisition_cost": 20,
        "customer_lifetime_periods": 6,
    })

    assert result["period_economics"]["operating_profit"] == -200
    assert result["period_economics"]["break_even_units"] is None
    assert result["period_economics"]["break_even_revenue"] is None
    assert result["period_economics"]["break_even_reached"] is False
    assert result["customer_economics"]["acquisition_payback_periods"] is None
    assert result["customer_economics"]["estimated_lifetime_gross_profit"] == -12
    assert result["customer_economics"]["ltv_to_cac_ratio"] == -0.6


def test_business_unit_economics_omits_customer_metrics_without_customer_assumptions():
    result = analyze_business_unit_economics({
        "price_per_unit": 25,
        "variable_cost_per_unit": 5,
        "fixed_cost_per_period": 0,
        "units_sold_per_period": 0,
    })

    assert result["period_economics"]["revenue"] == 0
    assert result["period_economics"]["operating_profit_margin_percent"] is None
    assert result["period_economics"]["break_even_units"] == 0
    assert result["period_economics"]["break_even_reached"] is True
    assert result["customer_economics"]["customer_acquisition_cost"] is None
    assert result["customer_economics"]["estimated_lifetime_gross_profit"] is None
    assert result["customer_economics"]["ltv_to_cac_ratio"] is None

    loss = analyze_business_unit_economics({
        "price_per_unit": 10,
        "variable_cost_per_unit": 12,
        "fixed_cost_per_period": 0,
        "units_sold_per_period": 1,
    })
    assert loss["period_economics"]["break_even_units"] == 0
    assert loss["period_economics"]["operating_profit"] == -2
    assert loss["period_economics"]["break_even_reached"] is False


@pytest.mark.parametrize(
    "arguments, message",
    [
        (
            {"price_per_unit": True, "variable_cost_per_unit": 1, "fixed_cost_per_period": 1, "units_sold_per_period": 1},
            "price_per_unit must be a finite number",
        ),
        (
            {"price_per_unit": 0, "variable_cost_per_unit": 1, "fixed_cost_per_period": 1, "units_sold_per_period": 1},
            "price_per_unit must be greater than zero",
        ),
        (
            {"price_per_unit": 10, "variable_cost_per_unit": -1, "fixed_cost_per_period": 1, "units_sold_per_period": 1},
            "variable_cost_per_unit must not be negative",
        ),
        (
            {"price_per_unit": 10, "variable_cost_per_unit": 1, "fixed_cost_per_period": -1, "units_sold_per_period": 1},
            "fixed_cost_per_period must not be negative",
        ),
        (
            {"price_per_unit": 10, "variable_cost_per_unit": 1, "fixed_cost_per_period": 1, "units_sold_per_period": -1},
            "units_sold_per_period must not be negative",
        ),
        (
            {"price_per_unit": 10, "variable_cost_per_unit": 1, "fixed_cost_per_period": 1, "units_sold_per_period": 1, "customer_lifetime_periods": 1201},
            "customer_lifetime_periods must be greater than zero and at most 1200",
        ),
        (
            {"price_per_unit": 10, "variable_cost_per_unit": 1, "fixed_cost_per_period": 1, "units_sold_per_period": 1, "currency": "USD$"},
            "currency must be a short alphanumeric label",
        ),
    ],
)
def test_business_unit_economics_rejects_invalid_assumptions(arguments, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        analyze_business_unit_economics(arguments)


def test_business_unit_economics_rejects_derived_amount_overflow():
    with pytest.raises(ValueError, match="Derived revenue exceeds the supported finite amount"):
        analyze_business_unit_economics({
            "price_per_unit": 1e15,
            "variable_cost_per_unit": 0,
            "fixed_cost_per_period": 0,
            "units_sold_per_period": 1e15,
        })



def test_business_unit_economics_rejects_unrepresentable_derived_ratios():
    with pytest.raises(ValueError, match="Derived break-even units exceed the supported finite range"):
        analyze_business_unit_economics({
            "price_per_unit": 1e-300,
            "variable_cost_per_unit": 0,
            "fixed_cost_per_period": 1.000000000000002e-285,
            "units_sold_per_period": 1e15,
        })

    with pytest.raises(ValueError, match="Derived contribution margin percentage exceeds the supported finite range"):
        analyze_business_unit_economics({
            "price_per_unit": 1e-320,
            "variable_cost_per_unit": 1e15,
            "fixed_cost_per_period": 0,
            "units_sold_per_period": 1,
        })

    with pytest.raises(ValueError, match="Derived operating profit margin percentage exceeds the supported finite range"):
        analyze_business_unit_economics({
            "price_per_unit": 1e15,
            "variable_cost_per_unit": 0,
            "fixed_cost_per_period": 1e15,
            "units_sold_per_period": 1e-320,
        })



def test_affiliate_marketing_economics_calculates_funnel_commissions_and_break_even():
    result = analyze_affiliate_marketing_economics({
        "sessions_per_period": 100000,
        "click_through_rate": 0.05,
        "conversion_rate": 0.03,
        "average_order_value": 100,
        "commission_rate": 0.08,
        "commission_approval_rate": 0.9,
        "traffic_cost_per_session": 0.005,
        "fixed_cost_per_period": 200,
        "currency": "usd",
    })

    assert result["status"] == "modeled"
    assert result["currency"] == "USD"
    assert result["funnel"]["expected_clicks"] == 5000
    assert result["funnel"]["expected_conversions"] == 150
    assert result["commission_economics"]["earnings_per_click"] == pytest.approx(0.216)
    assert result["commission_economics"]["approved_commission_per_conversion"] == pytest.approx(7.2)
    period = result["period_economics"]
    assert period["estimated_order_sales"] == 15000
    assert period["gross_commissions"] == 1200
    assert period["approved_commissions"] == 1080
    assert period["traffic_costs"] == 500
    assert period["total_costs"] == 700
    assert period["operating_profit"] == 380
    assert period["break_even_sessions"] == 34483
    assert period["break_even_reached"] is True
    assert "not a forecast" in result["interpretation"]


def test_affiliate_marketing_economics_reports_loss_and_unreachable_break_even():
    result = analyze_affiliate_marketing_economics({
        "sessions_per_period": 10000,
        "click_through_rate": 0.02,
        "conversion_rate": 0.01,
        "average_order_value": 50,
        "commission_rate": 0.05,
        "traffic_cost_per_session": 0.01,
        "fixed_cost_per_period": 100,
    })

    assert result["period_economics"]["operating_profit"] == -195
    assert result["period_economics"]["break_even_sessions"] is None
    assert result["period_economics"]["break_even_reached"] is False


@pytest.mark.parametrize(
    "arguments, message",
    [
        (
            {"sessions_per_period": -1, "click_through_rate": 0.1, "conversion_rate": 0.1, "average_order_value": 10, "commission_rate": 0.1},
            "sessions_per_period must not be negative",
        ),
        (
            {"sessions_per_period": 1, "click_through_rate": 1.1, "conversion_rate": 0.1, "average_order_value": 10, "commission_rate": 0.1},
            "click_through_rate must be between zero and one",
        ),
        (
            {"sessions_per_period": 1, "click_through_rate": 0.1, "conversion_rate": 0.1, "average_order_value": 10, "commission_rate": -0.1},
            "commission_rate must be between zero and one",
        ),
        (
            {"sessions_per_period": 1, "click_through_rate": 0.1, "conversion_rate": 0.1, "average_order_value": 0, "commission_rate": 0.1},
            "average_order_value must be greater than zero",
        ),
        (
            {"sessions_per_period": 1, "click_through_rate": 0.1, "conversion_rate": 0.1, "average_order_value": 10, "commission_rate": 0.1, "commission_approval_rate": float("nan")},
            "commission_approval_rate must be a finite number",
        ),
        (
            {"sessions_per_period": 1, "click_through_rate": 0.1, "conversion_rate": 0.1, "average_order_value": 10, "commission_rate": 0.1, "currency": "USD$"},
            "currency must be a short alphanumeric label",
        ),
    ],
)
def test_affiliate_marketing_economics_rejects_invalid_assumptions(arguments, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        analyze_affiliate_marketing_economics(arguments)


def test_affiliate_marketing_economics_rejects_derived_amount_and_ratio_overflow():
    with pytest.raises(ValueError, match="Derived estimated order sales exceeds the supported finite amount"):
        analyze_affiliate_marketing_economics({
            "sessions_per_period": 1e15,
            "click_through_rate": 1,
            "conversion_rate": 1,
            "average_order_value": 1e15,
            "commission_rate": 0.1,
        })

    with pytest.raises(ValueError, match="Derived break-even sessions exceed the supported finite range"):
        analyze_affiliate_marketing_economics({
            "sessions_per_period": 1,
            "click_through_rate": 1e-15,
            "conversion_rate": 1,
            "average_order_value": 1,
            "commission_rate": 1,
            "fixed_cost_per_period": 10,
        })



def test_affiliate_campaign_performance_reconciles_actual_commission_and_cash_states():
    result = analyze_affiliate_campaign_performance({
        "sessions": 50000, "clicks": 2500, "conversions": 100, "orders": 100,
        "attributed_order_sales": 12000, "gross_commissions": 1200,
        "approved_commissions": 1080, "paid_commissions": 900,
        "traffic_costs": 200, "fixed_costs": 100, "currency": "usd",
    })
    assert result["status"] == "observed"
    assert result["data_basis"] == "actual_reported_metrics"
    assert result["currency"] == "USD"
    assert result["funnel_metrics"]["click_through_rate_percent"] == 5
    assert result["funnel_metrics"]["click_to_conversion_rate_percent"] == 4
    assert result["funnel_metrics"]["average_order_value"] == 120
    assert result["commission_reconciliation"]["approval_rate_percent"] == 90
    assert result["commission_reconciliation"]["payout_rate_percent"] == pytest.approx(83.33333333)
    assert result["commission_reconciliation"]["unpaid_approved_commissions"] == 180
    assert result["commission_reconciliation"]["gross_earnings_per_click"] == 0.48
    assert result["commission_reconciliation"]["approved_earnings_per_click"] == 0.432
    assert result["commission_reconciliation"]["paid_earnings_per_click"] == 0.36
    period = result["period_economics"]
    assert period["total_costs"] == 300
    assert period["operating_profit_on_approved_commissions"] == 780
    assert period["cash_result_on_paid_commissions"] == 600
    assert period["return_on_costs_percent"] == 260
    assert period["cash_return_on_costs_percent"] == 200
    assert period["approved_commission_per_thousand_sessions"] == 21.6
    assert period["break_even_sessions_at_observed_unit_economics"] == 5682
    assert period["break_even_reached_on_approved_commissions"] is True
    assert period["cash_positive_on_paid_commissions"] is True


def test_affiliate_campaign_performance_does_not_treat_approved_commissions_as_cash():
    result = analyze_affiliate_campaign_performance({
        "sessions": 1000, "clicks": 10, "conversions": 1, "orders": 1,
        "attributed_order_sales": 100, "gross_commissions": 10,
        "approved_commissions": 10, "traffic_costs": 20, "fixed_costs": 100,
    })
    assert result["period_economics"]["operating_profit_on_approved_commissions"] == -110
    assert result["period_economics"]["cash_result_on_paid_commissions"] is None
    assert result["commission_reconciliation"]["paid_commissions"] is None
    assert result["commission_reconciliation"]["unpaid_approved_commissions"] is None
    assert result["period_economics"]["break_even_sessions_at_observed_unit_economics"] is None
    assert result["period_economics"]["cash_positive_on_paid_commissions"] is None


@pytest.mark.parametrize(
    "arguments, message",
    [
        ({"sessions": -1, "clicks": 0, "conversions": 0, "orders": 0, "attributed_order_sales": 0, "gross_commissions": 0, "approved_commissions": 0},
         "sessions must be a non-negative whole-number count"),
        ({"sessions": 1.5, "clicks": 0, "conversions": 0, "orders": 0, "attributed_order_sales": 0, "gross_commissions": 0, "approved_commissions": 0},
         "sessions must be a non-negative whole-number count"),
        ({"sessions": 1, "clicks": 0, "conversions": 0, "orders": 0, "attributed_order_sales": 0, "gross_commissions": 10, "approved_commissions": 11},
         "approved_commissions must not exceed gross_commissions"),
        ({"sessions": 1, "clicks": 0, "conversions": 0, "orders": 0, "attributed_order_sales": 0, "gross_commissions": 10, "approved_commissions": 10, "paid_commissions": 11},
         "paid_commissions must not exceed approved_commissions"),
        ({"sessions": 1, "clicks": 0, "conversions": 0, "orders": 0, "attributed_order_sales": 1, "gross_commissions": 0, "approved_commissions": 0},
         "attributed_order_sales must be zero when orders is zero"),
        ({"sessions": 1, "clicks": 0, "conversions": 0, "orders": 0, "attributed_order_sales": 0, "gross_commissions": 0, "approved_commissions": 0, "currency": "USD$"},
         "currency must be a short alphanumeric label"),
    ],
)
def test_affiliate_campaign_performance_rejects_inconsistent_reported_data(arguments, message):
    with pytest.raises(ValueError, match=re.escape(message)):
        analyze_affiliate_campaign_performance(arguments)


def test_affiliate_campaign_performance_rejects_derived_amount_overflow():
    with pytest.raises(ValueError, match="Derived total costs exceeds the supported finite amount"):
        analyze_affiliate_campaign_performance({
            "sessions": 1, "clicks": 1, "conversions": 1, "orders": 1,
            "attributed_order_sales": 1, "gross_commissions": 1,
            "approved_commissions": 1, "traffic_costs": 1e15, "fixed_costs": 1e15,
        })

def _business_model_payload(name, **overrides):
    payload = {
        "name": name,
        "model_type": "software_saas",
        "buyer": "Small operators with a recurring workflow problem",
        "problem": "Existing manual processing takes several hours each week",
        "value_proposition": "A small automation reduces repetitive processing time",
        "monetization": "Monthly subscription per workspace",
        "acquisition_channel": "Founder-led product demonstrations and search content",
        "delivery_plan": "Build a narrow hosted prototype and onboard a pilot customer",
        "validation_experiment": "Offer a working prototype to five qualified target buyers",
        "evidence_note": "Reviewed current buyer interviews and two independent market sources.",
        "evidence_urls": ["https://example.com/research"],
        "demand_evidence_status": "verified",
        "buyer_validation_status": "paid_customer",
        "acquisition_channel_status": "repeatable",
        "legal_platform_status": "cleared",
        "delivery_feasibility": 0.8,
        "repeatability": 0.9,
        "scalability": 0.85,
        "downside_risk": 0.2,
        "startup_cash_required": 1000,
        "time_to_first_cash_days": 30,
        "price_per_unit": 50,
        "variable_cost_per_unit": 10,
        "fixed_cost_per_period": 200,
        "units_sold_per_period": 20,
    }
    payload.update(overrides)
    return payload


def test_business_model_evaluator_ranks_by_evidence_economics_cash_and_time():
    result = evaluate_business_models({
        "currency": "USD",
        "period_label": "month",
        "models": [
            _business_model_payload("Recurring software"),
            _business_model_payload(
                "Productized service",
                model_type="productized_service",
                buyer="Teams that need a recurring reporting deliverable",
                problem="Reporting work is slow and inconsistent",
                value_proposition="A fixed-scope service delivers standardized reports",
                monetization="Fixed monthly service retainer",
                acquisition_channel="Targeted demonstrations and partner referrals",
                delivery_plan="Use a repeatable workflow and checklist to deliver reports",
                demand_evidence_status="partial",
                buyer_validation_status="interviewed",
                acquisition_channel_status="tested",
                delivery_feasibility=0.95,
                repeatability=0.55,
                scalability=0.35,
                downside_risk=0.3,
                startup_cash_required=100,
                time_to_first_cash_days=10,
                price_per_unit=100,
                variable_cost_per_unit=20,
                fixed_cost_per_period=50,
                units_sold_per_period=2,
            ),
        ],
    })

    assert result["status"] == "compared"
    assert result["currency"] == "USD"
    assert result["period_label"] == "month"
    ranked = result["ranked_by_readiness"]
    assert len(ranked) == 2
    assert ranked[0]["rank"] == 1
    assert ranked[0]["name"] == "Recurring software"
    assert ranked[0]["readiness_score"] > ranked[1]["readiness_score"]
    software = next(item for item in result["models"] if item["name"] == "Recurring software")
    assert software["unit_economics"]["unit_economics"]["contribution_margin_percent"] == 80
    assert software["unit_economics"]["period_economics"]["break_even_units"] == 5
    assert software["status"] == "validation_candidate"
    assert software["eligible_for_validation"] is True
    assert software["excluded_from_ranking"] is False
    assert software["readiness_score"] is not None
    assert "not a probability of success" in result["score_interpretation"]


def test_business_model_evaluator_does_not_score_missing_material_inputs():
    incomplete = _business_model_payload("Missing time estimate")
    incomplete.pop("time_to_first_cash_days")
    result = evaluate_business_models({
        "currency": "USD",
        "period_label": "month",
        "models": [_business_model_payload("Complete"), incomplete],
    })
    item = next(model for model in result["models"] if model["name"] == "Missing time estimate")
    assert item["status"] == "incomplete"
    assert item["readiness_score"] is None
    assert "time_to_first_cash_days" in item["missing_inputs"]
    assert {row["name"] for row in result["ranked_by_readiness"]} == {"Complete"}


def test_business_model_evaluator_keeps_legal_holds_out_of_the_ranking():
    blocked = _business_model_payload("Blocked model", legal_platform_status="blocked")
    review = _business_model_payload("Review needed", legal_platform_status="review_required")
    result = evaluate_business_models({
        "currency": "USD",
        "period_label": "month",
        "models": [blocked, review],
    })
    by_name = {model["name"]: model for model in result["models"]}
    assert by_name["Blocked model"]["status"] == "blocked"
    assert by_name["Blocked model"]["readiness_score"] is None
    assert by_name["Review needed"]["status"] == "hold_for_legal_review"
    assert by_name["Review needed"]["readiness_score"] is not None
    assert by_name["Review needed"]["excluded_from_ranking"] is True
    assert result["ranked_by_readiness"] == []


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"delivery_feasibility": 1.1}, "delivery_feasibility must be between 0 and 1"),
        ({"demand_evidence_status": "guaranteed"}, "has an unsupported status value"),
        ({"demand_evidence_status": "verified", "evidence_urls": []}, "cannot mark demand evidence verified"),
        ({"evidence_urls": ["http://example.com/source"]}, "valid public HTTPS URLs"),
        ({"price_per_unit": 0}, "price_per_unit must be greater than zero"),
        ({"startup_cash_required": -1}, "startup_cash_required must not be negative"),
    ],
)
def test_business_model_evaluator_rejects_invalid_inputs(overrides, message):
    with pytest.raises(ValueError, match=message):
        evaluate_business_models({
            "currency": "USD",
            "period_label": "month",
            "models": [
                _business_model_payload("Option A", **overrides),
                _business_model_payload("Option B"),
            ],
        })


def test_business_model_evaluator_rejects_invalid_currency():
    with pytest.raises(ValueError, match="currency must be a short alphanumeric label"):
        evaluate_business_models({
            "currency": "USD$",
            "period_label": "month",
            "models": [_business_model_payload("Option A"), _business_model_payload("Option B")],
        })


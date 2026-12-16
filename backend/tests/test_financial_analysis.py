import pytest

from app.financial_analysis import analyze_investment_case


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
    with pytest.raises(ValueError, match=message):
        analyze_investment_case(arguments)

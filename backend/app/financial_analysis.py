"""Deterministic, assumption-based financial scenario modelling.

This module computes descriptive cash-flow metrics only. It does not fetch
market data, recommend securities, or execute trades, payments, or transfers.
"""

import math
from typing import Any


_MAX_PERIODS = 60
_MAX_ABSOLUTE_AMOUNT = 1_000_000_000_000_000
_IRR_MIN_RATE = -0.99
_IRR_MAX_RATE = 9_999.0


def _finite_number(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite number.")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be a finite number.") from exc
    if not math.isfinite(number):
        raise ValueError(f"{field} must be a finite number.")
    if abs(number) > _MAX_ABSOLUTE_AMOUNT:
        raise ValueError(f"{field} exceeds the supported absolute amount.")
    return number


def _npv(initial_investment: float, cash_flows: list[float], rate: float) -> float:
    base = 1.0 + rate
    if base <= 0:
        raise ValueError("The discount rate must be greater than -100%.")
    return math.fsum(
        [-initial_investment]
        + [cash_flow / (base ** period) for period, cash_flow in enumerate(cash_flows, 1)]
    )


def _find_irr_candidates(
    initial_investment: float,
    cash_flows: list[float],
) -> list[float]:
    """Find sign-changing IRR roots over a bounded rate interval.

    A cash-flow series can have multiple IRRs. Returning every detected root
    avoids presenting one arbitrarily selected rate as the only answer.
    """
    # Keep the lowest discount factor at 1% per period. At 60 periods,
    # searching down to -99.99% underflows (0.0001 ** 60 == 0.0), which
    # would divide by zero during NPV evaluation.
    lower_log = math.log(1.0 + _IRR_MIN_RATE)
    upper_log = math.log(1.0 + _IRR_MAX_RATE)
    samples = 1600
    step = (upper_log - lower_log) / samples

    def value(rate: float) -> float:
        return _npv(initial_investment, cash_flows, rate)

    roots: list[float] = []
    previous_rate = math.exp(lower_log) - 1.0
    previous_value = value(previous_rate)

    for index in range(1, samples + 1):
        current_rate = math.exp(lower_log + step * index) - 1.0
        current_value = value(current_rate)

        if previous_value == 0.0:
            candidate = previous_rate
        elif current_value == 0.0:
            candidate = current_rate
        elif (previous_value < 0 < current_value) or (current_value < 0 < previous_value):
            low, high = previous_rate, current_rate
            low_value = previous_value
            for _ in range(80):
                middle = (low + high) / 2.0
                middle_value = value(middle)
                if abs(middle_value) <= 1e-10:
                    low = high = middle
                    break
                if (low_value < 0 < middle_value) or (middle_value < 0 < low_value):
                    high = middle
                else:
                    low = middle
                    low_value = middle_value
            candidate = (low + high) / 2.0
        else:
            candidate = None

        if candidate is not None and not any(abs(candidate - root) <= 1e-7 for root in roots):
            roots.append(candidate)

        previous_rate = current_rate
        previous_value = current_value

    return sorted(roots)


def _payback_period(
    initial_investment: float,
    cash_flows: list[float],
    rate: float | None,
) -> float | None:
    cumulative = -initial_investment
    for index, cash_flow in enumerate(cash_flows):
        period_cash_flow = (
            cash_flow / ((1.0 + rate) ** (index + 1))
            if rate is not None
            else cash_flow
        )
        previous = cumulative
        cumulative += period_cash_flow
        if previous < 0 <= cumulative and period_cash_flow > 0:
            return index + (-previous / period_cash_flow)
    return None


def analyze_investment_case(arguments: dict[str, Any]) -> dict[str, Any]:
    """Return NPV, IRR, ROI and payback metrics for one supplied cash-flow case."""
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")

    initial = _finite_number(arguments.get("initial_investment"), "initial_investment")
    if initial <= 0:
        raise ValueError("initial_investment must be greater than zero.")

    raw_cash_flows = arguments.get("cash_flows")
    if not isinstance(raw_cash_flows, list) or not 1 <= len(raw_cash_flows) <= _MAX_PERIODS:
        raise ValueError(f"cash_flows must contain 1-{_MAX_PERIODS} periodic values.")

    cash_flows = [
        _finite_number(value, f"cash_flows[{index}]")
        for index, value in enumerate(raw_cash_flows)
    ]

    discount_rate = _finite_number(arguments.get("discount_rate"), "discount_rate")
    if not -0.99 <= discount_rate <= 10:
        raise ValueError("discount_rate must be between -0.99 and 10 (periodic decimal rate).")

    raw_currency = arguments.get("currency")
    if raw_currency is not None and not isinstance(raw_currency, str):
        raise ValueError("currency must be a short alphanumeric label.")
    currency = (raw_currency or "").strip().upper()
    if len(currency) > 12 or (currency and not currency.replace("-", "").isalnum()):
        raise ValueError("currency must be a short alphanumeric label.")

    npv_value = _npv(initial, cash_flows, discount_rate)
    total_future_cash_flow = math.fsum(cash_flows)
    total_profit = total_future_cash_flow - initial
    roi_percent = (total_profit / initial) * 100.0
    if not math.isfinite(roi_percent):
        raise ValueError(
            "The derived ROI exceeds the supported finite numeric range; use a larger initial investment or smaller cash flows."
        )
    irr_candidates = _find_irr_candidates(initial, cash_flows)

    if len(irr_candidates) == 1:
        irr_status = "unique_detected"
        irr_value: float | None = irr_candidates[0]
    elif len(irr_candidates) > 1:
        irr_status = "multiple_detected"
        irr_value = None
    else:
        irr_status = "no_sign_change_root_detected"
        irr_value = None

    undiscounted_payback = _payback_period(initial, cash_flows, None)
    discounted_payback = _payback_period(initial, cash_flows, discount_rate)
    return {
        "status": "modeled",
        "currency": currency or None,
        "periods": len(cash_flows),
        "metrics": {
            "npv": round(npv_value, 8),
            "irr_per_period": round(irr_value, 10) if irr_value is not None else None,
            "irr_candidates_per_period": [round(value, 10) for value in irr_candidates],
            "irr_status": irr_status,
            "irr_search_rate_bounds_per_period": {
                "minimum": _IRR_MIN_RATE,
                "maximum": _IRR_MAX_RATE,
            },
            "roi_percent": round(roi_percent, 8),
            "net_profit": round(total_profit, 8),
            "undiscounted_payback_period": (
                round(undiscounted_payback, 8) if undiscounted_payback is not None else None
            ),
            "discounted_payback_period": (
                round(discounted_payback, 8) if discounted_payback is not None else None
            ),
        },
        "assumptions": {
            "initial_investment": initial,
            "future_net_cash_flows": cash_flows,
            "discount_rate_per_period": discount_rate,
            "cash_flows_are_evenly_spaced": True,
            "currency_is_a_label_not_a_conversion": True,
        },
        "limitations": [
            "Results depend entirely on the supplied cash flows and discount-rate assumption.",
            "Taxes, financing costs, inflation, terminal value, liquidity, market risk and execution costs are not inferred.",
            "IRR candidates are detected by sign changes from -99% to 9,999% per period; roots outside that interval or tangent roots without a sign change may not be detected.",
            "This is financial modelling, not a recommendation or an executed investment.",
        ],
    }



def analyze_investment_sensitivity(arguments: dict[str, Any]) -> dict[str, Any]:
    """Calculate NPV and discounted payback across a bounded discount-rate grid."""
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")

    raw_rates = arguments.get("discount_rates")
    if not isinstance(raw_rates, list) or not 2 <= len(raw_rates) <= 20:
        raise ValueError("discount_rates must contain 2-20 rates.")

    rates = [
        _finite_number(rate, f"discount_rates[{index}]")
        for index, rate in enumerate(raw_rates)
    ]
    if any(not -0.99 <= rate <= 10 for rate in rates):
        raise ValueError("Each discount rate must be between -0.99 and 10.")
    if len(set(rates)) != len(rates):
        raise ValueError("discount_rates must be unique.")

    # Validate the cash flows and shared currency label once through the
    # canonical single-case analysis path. IRR is independent of the discount
    # rate used to calculate NPV, so it need not be recomputed for every point.
    baseline = analyze_investment_case({
        "initial_investment": arguments.get("initial_investment"),
        "cash_flows": arguments.get("cash_flows"),
        "discount_rate": rates[0],
        "currency": arguments.get("currency"),
    })
    initial = baseline["assumptions"]["initial_investment"]
    cash_flows = baseline["assumptions"]["future_net_cash_flows"]
    points = []
    for rate in sorted(rates):
        npv_value = _npv(initial, cash_flows, rate)
        discounted_payback = _payback_period(initial, cash_flows, rate)
        if not math.isfinite(npv_value):
            raise ValueError("A sensitivity NPV exceeds the supported finite numeric range.")
        points.append({
            "discount_rate_per_period": rate,
            "npv": round(npv_value, 8),
            "discounted_payback_period": (
                round(discounted_payback, 8)
                if discounted_payback is not None
                else None
            ),
        })

    return {
        "status": "sensitivity_analyzed",
        "currency": baseline["currency"],
        "periods": baseline["periods"],
        "irr_per_period": baseline["metrics"]["irr_per_period"],
        "irr_candidates_per_period": baseline["metrics"]["irr_candidates_per_period"],
        "irr_status": baseline["metrics"]["irr_status"],
        "points": points,
        "assumptions": {
            **baseline["assumptions"],
            "discount_rates_per_period": sorted(rates),
        },
        "interpretation": (
            "Each point recomputes NPV and discounted payback using the same cash flows "
            "and a different periodic discount-rate assumption. This is sensitivity "
            "analysis, not a forecast or investment recommendation."
        ),
        "limitations": baseline["limitations"],
    }


def compare_investment_scenarios(arguments: dict[str, Any]) -> dict[str, Any]:
    """Compare 2-8 supplied scenarios on one common discount-rate and unit basis."""
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")

    raw_scenarios = arguments.get("scenarios")
    if not isinstance(raw_scenarios, list) or not 2 <= len(raw_scenarios) <= 8:
        raise ValueError("scenarios must contain 2-8 scenario objects.")

    discount_rate = _finite_number(arguments.get("discount_rate"), "discount_rate")
    if not -0.99 <= discount_rate <= 10:
        raise ValueError("discount_rate must be between -0.99 and 10 (periodic decimal rate).")

    raw_currency = arguments.get("currency")
    if raw_currency is not None and not isinstance(raw_currency, str):
        raise ValueError("currency must be a short alphanumeric label.")
    currency = (raw_currency or "").strip().upper()
    if len(currency) > 12 or (currency and not currency.replace("-", "").isalnum()):
        raise ValueError("currency must be a short alphanumeric label.")

    names: set[str] = set()
    cases: list[dict[str, Any]] = []
    common_periods: int | None = None
    for index, scenario in enumerate(raw_scenarios):
        if not isinstance(scenario, dict):
            raise ValueError(f"scenarios[{index}] must be an object.")
        name = scenario.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
            raise ValueError(f"scenarios[{index}].name must contain 1-100 characters.")
        name = name.strip()
        normalized_name = name.casefold()
        if normalized_name in names:
            raise ValueError("Scenario names must be unique, ignoring case.")
        names.add(normalized_name)

        analysis = analyze_investment_case({
            "initial_investment": scenario.get("initial_investment"),
            "cash_flows": scenario.get("cash_flows"),
            "discount_rate": discount_rate,
        })
        periods = analysis["periods"]
        if common_periods is None:
            common_periods = periods
        elif periods != common_periods:
            raise ValueError(
                "All scenarios must use the same number of evenly spaced periods for direct comparison."
            )
        cases.append({
            "name": name,
            "metrics": analysis["metrics"],
        })

    ranked = sorted(
        cases,
        key=lambda item: item["metrics"]["npv"],
        reverse=True,
    )
    ranked_by_npv: list[dict[str, Any]] = []
    previous_npv: float | None = None
    previous_rank = 0
    for index, item in enumerate(ranked, start=1):
        current_npv = item["metrics"]["npv"]
        # Rank against the rounded metric that is actually returned to the
        # caller, so displayed ties are never broken by hidden float precision.
        rank = previous_rank if current_npv == previous_npv else index
        ranked_by_npv.append({
            "rank": rank,
            "name": item["name"],
            "npv": current_npv,
        })
        previous_npv = current_npv
        previous_rank = rank
    return {
        "status": "compared",
        "currency": currency or None,
        "discount_rate_per_period": discount_rate,
        "periods": common_periods,
        "cases": cases,
        "ranked_by_npv": ranked_by_npv,
        "comparison_basis": (
            "All cases use the same periodic discount rate, currency/unit label, period duration, timing convention, and number of evenly spaced periods. "
            "Equal displayed NPVs share a rank; ranking is a mathematical comparison only, not an investment recommendation."
        ),
        "limitations": [
            "Results depend on the supplied assumptions and cash flows; no prices or future returns are predicted.",
            "Differences in risk, liquidity, taxes, financing, timing within periods, and execution costs are not modelled.",
            "This tool does not recommend securities, place trades, transfer funds, make purchases, or authorize payments.",
        ],
    }

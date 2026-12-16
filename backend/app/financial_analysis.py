"""Deterministic, assumption-based financial scenario modelling.

This module computes descriptive cash-flow metrics only. It does not fetch
market data, recommend securities, or execute trades, payments, or transfers.
"""

import math
from typing import Any


_MAX_PERIODS = 60
_MAX_ABSOLUTE_AMOUNT = 1_000_000_000_000_000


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
    lower_log = math.log(0.0001)  # rates down to -99.99%
    upper_log = math.log(10_000.0)  # rates up to 9,999 per period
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

    currency = str(arguments.get("currency") or "").strip().upper()
    if len(currency) > 12 or (currency and not currency.replace("-", "").isalnum()):
        raise ValueError("currency must be a short alphanumeric label.")

    npv_value = _npv(initial, cash_flows, discount_rate)
    total_future_cash_flow = math.fsum(cash_flows)
    total_profit = total_future_cash_flow - initial
    roi_percent = total_profit / initial * 100.0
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
            "IRR candidates are detected by sign changes within the searched rate interval; no detected root is not proof that no mathematical root exists.",
            "This is financial modelling, not a recommendation or an executed investment.",
        ],
    }

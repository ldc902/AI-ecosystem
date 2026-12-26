"""Deterministic, assumption-based financial scenario modelling.

This module computes descriptive cash-flow metrics only. It does not fetch
market data, recommend securities, or execute trades, payments, or transfers.
"""

import math
from typing import Any
from urllib.parse import urlsplit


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



def analyze_business_unit_economics(arguments: dict[str, Any]) -> dict[str, Any]:
    """Model supplied per-unit, operating-cost, break-even and customer economics.

    This is a transparent arithmetic model, not a revenue forecast, business
    recommendation, promise of earnings, investment instruction, or payment.
    """
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")

    price = _finite_number(arguments.get("price_per_unit"), "price_per_unit")
    variable_cost = _finite_number(arguments.get("variable_cost_per_unit"), "variable_cost_per_unit")
    fixed_cost = _finite_number(arguments.get("fixed_cost_per_period"), "fixed_cost_per_period")
    units_sold = _finite_number(arguments.get("units_sold_per_period"), "units_sold_per_period")
    units_per_customer = _finite_number(
        arguments.get("units_per_customer_per_period", 1),
        "units_per_customer_per_period",
    )

    if price <= 0:
        raise ValueError("price_per_unit must be greater than zero.")
    if variable_cost < 0:
        raise ValueError("variable_cost_per_unit must not be negative.")
    if fixed_cost < 0:
        raise ValueError("fixed_cost_per_period must not be negative.")
    if units_sold < 0:
        raise ValueError("units_sold_per_period must not be negative.")
    if units_per_customer < 0:
        raise ValueError("units_per_customer_per_period must not be negative.")

    acquisition_raw = arguments.get("customer_acquisition_cost")
    acquisition_cost = (
        _finite_number(acquisition_raw, "customer_acquisition_cost")
        if acquisition_raw is not None
        else None
    )
    if acquisition_cost is not None and acquisition_cost < 0:
        raise ValueError("customer_acquisition_cost must not be negative.")

    lifetime_raw = arguments.get("customer_lifetime_periods")
    lifetime_periods = (
        _finite_number(lifetime_raw, "customer_lifetime_periods")
        if lifetime_raw is not None
        else None
    )
    if lifetime_periods is not None and not 0 < lifetime_periods <= 1200:
        raise ValueError("customer_lifetime_periods must be greater than zero and at most 1200.")

    raw_currency = arguments.get("currency")
    if raw_currency is not None and not isinstance(raw_currency, str):
        raise ValueError("currency must be a short alphanumeric label.")
    currency = (raw_currency or "").strip().upper()
    if len(currency) > 12 or (currency and not currency.replace("-", "").isalnum()):
        raise ValueError("currency must be a short alphanumeric label.")

    def bounded_amount(value: float, field: str) -> float:
        if not math.isfinite(value) or abs(value) > _MAX_ABSOLUTE_AMOUNT:
            raise ValueError(f"Derived {field} exceeds the supported finite amount.")
        return value

    contribution_per_unit = price - variable_cost
    revenue = bounded_amount(price * units_sold, "revenue")
    variable_cost_total = bounded_amount(variable_cost * units_sold, "variable costs")
    gross_profit = bounded_amount(revenue - variable_cost_total, "gross profit")
    operating_profit = bounded_amount(gross_profit - fixed_cost, "operating profit")
    contribution_margin_percent = contribution_per_unit / price * 100.0
    if not math.isfinite(contribution_margin_percent):
        raise ValueError("Derived contribution margin percentage exceeds the supported finite range.")
    operating_margin_percent = operating_profit / revenue * 100.0 if revenue > 0 else None
    if operating_margin_percent is not None and not math.isfinite(operating_margin_percent):
        raise ValueError("Derived operating profit margin percentage exceeds the supported finite range.")

    if fixed_cost == 0:
        break_even_units = 0
    elif contribution_per_unit > 0:
        break_even_ratio = fixed_cost / contribution_per_unit
        if not math.isfinite(break_even_ratio) or break_even_ratio > _MAX_ABSOLUTE_AMOUNT:
            raise ValueError("Derived break-even units exceed the supported finite range.")
        break_even_units = math.ceil(break_even_ratio)
    else:
        break_even_units = None
    break_even_revenue = (
        bounded_amount(break_even_units * price, "break-even revenue")
        if break_even_units is not None
        else None
    )

    contribution_per_customer = bounded_amount(
        contribution_per_unit * units_per_customer,
        "per-customer contribution",
    )
    lifetime_gross_profit = (
        bounded_amount(
            contribution_per_customer * lifetime_periods,
            "estimated lifetime gross profit",
        )
        if lifetime_periods is not None
        else None
    )
    acquisition_payback_periods = None
    if acquisition_cost is not None:
        if acquisition_cost == 0:
            acquisition_payback_periods = 0.0
        elif contribution_per_customer > 0:
            acquisition_payback_periods = acquisition_cost / contribution_per_customer
            if not math.isfinite(acquisition_payback_periods):
                raise ValueError("Derived customer acquisition payback exceeds the supported finite range.")

    ltv_to_cac = (
        lifetime_gross_profit / acquisition_cost
        if lifetime_gross_profit is not None and acquisition_cost is not None and acquisition_cost > 0
        else None
    )
    if ltv_to_cac is not None and not math.isfinite(ltv_to_cac):
        raise ValueError("Derived LTV-to-CAC ratio exceeds the supported finite range.")

    return {
        "status": "modeled",
        "currency": currency or None,
        "unit_economics": {
            "price_per_unit": price,
            "variable_cost_per_unit": variable_cost,
            "contribution_margin_per_unit": round(contribution_per_unit, 8),
            "contribution_margin_percent": round(contribution_margin_percent, 8),
            "gross_margin_percent": round(contribution_margin_percent, 8),
        },
        "period_economics": {
            "units_sold": units_sold,
            "revenue": round(revenue, 8),
            "variable_costs": round(variable_cost_total, 8),
            "gross_profit": round(gross_profit, 8),
            "fixed_costs": fixed_cost,
            "operating_profit": round(operating_profit, 8),
            "operating_profit_margin_percent": (
                round(operating_margin_percent, 8)
                if operating_margin_percent is not None
                else None
            ),
            "break_even_units": break_even_units,
            "break_even_revenue": round(break_even_revenue, 8) if break_even_revenue is not None else None,
            "break_even_reached": operating_profit >= 0,
        },
        "customer_economics": {
            "units_per_customer_per_period": units_per_customer,
            "contribution_per_customer_per_period": round(contribution_per_customer, 8),
            "customer_acquisition_cost": acquisition_cost,
            "acquisition_payback_periods": (
                round(acquisition_payback_periods, 8)
                if acquisition_payback_periods is not None
                else None
            ),
            "customer_lifetime_periods": lifetime_periods,
            "estimated_lifetime_gross_profit": (
                round(lifetime_gross_profit, 8)
                if lifetime_gross_profit is not None
                else None
            ),
            "ltv_to_cac_ratio": round(ltv_to_cac, 8) if ltv_to_cac is not None else None,
        },
        "assumptions": {
            "all_costs_and_revenue_use_the_same_currency": True,
            "fixed_costs_and_sales_share_one_period": True,
            "customer_units_and_lifetime_use_the_same_period": True,
            "customer_lifetime_value_uses_undiscounted_contribution": True,
            "break_even_units_are_rounded_up_to_whole_units": True,
            "currency_is_a_label_not_a_conversion": True,
        },
        "interpretation": (
            "These results are arithmetic outputs from the supplied unit price, variable cost, "
            "fixed cost, sales volume, and optional customer assumptions. A positive modelled "
            "operating profit is not evidence that future sales will occur or that the business "
            "will be profitable in practice."
        ),
        "limitations": [
            "No sales, demand, conversion, churn, retention, market-size, or customer-growth forecast is inferred.",
            "Taxes, financing, owner compensation, refunds, discounts, payment fees, inventory timing, working capital, and one-off costs are excluded unless reflected in supplied costs.",
            "LTV uses undiscounted contribution and the supplied customer lifetime; it is not a guaranteed customer value.",
            "LTV-to-CAC is omitted unless both customer lifetime and a positive acquisition cost are supplied.",
            "This calculation does not invest funds, buy advertising, invoice or charge customers, execute payments, or guarantee earnings.",
        ],
    }




def evaluate_business_models(arguments: dict[str, Any]) -> dict[str, Any]:
    """Compare business models using evidence, delivery and supplied unit economics.

    The readiness score is a transparent prioritization heuristic, not a
    probability of success, forecast, recommendation, or authorization.
    Incomplete models are returned without a score; blocked models are never ranked.
    """
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")
    models = arguments.get("models")
    if not isinstance(models, list) or not 2 <= len(models) <= 8:
        raise ValueError("models must contain 2-8 business model objects.")

    raw_currency = arguments.get("currency")
    if not isinstance(raw_currency, str):
        raise ValueError("currency must be a short alphanumeric label.")
    currency = raw_currency.strip().upper()
    if not 1 <= len(currency) <= 12 or not currency.replace("-", "").isalnum():
        raise ValueError("currency must be a short alphanumeric label.")
    raw_period = arguments.get("period_label")
    if not isinstance(raw_period, str) or not 2 <= len(raw_period.strip()) <= 24:
        raise ValueError("period_label must contain 2-24 characters, such as month or week.")
    period = " ".join(raw_period.split())

    allowed = {
        "demand_evidence_status": {"verified", "partial", "hypothesis", "unknown"},
        "buyer_validation_status": {"paid_customer", "signed_commitment", "interviewed", "waitlist", "none", "unknown"},
        "acquisition_channel_status": {"repeatable", "tested", "untested", "unknown"},
        "legal_platform_status": {"cleared", "review_required", "blocked", "unknown"},
    }
    mapped = {
        "demand_evidence_status": {"verified": 1.0, "partial": 0.5, "hypothesis": 0.25, "unknown": 0.0},
        "buyer_validation_status": {"paid_customer": 1.0, "signed_commitment": 0.9, "interviewed": 0.6, "waitlist": 0.3, "none": 0.0, "unknown": 0.0},
        "acquisition_channel_status": {"repeatable": 1.0, "tested": 0.6, "untested": 0.25, "unknown": 0.0},
    }
    weights = {
        "demand_evidence": 0.15, "buyer_validation": 0.15,
        "acquisition_channel": 0.10, "delivery_feasibility": 0.10,
        "unit_economics": 0.20, "repeatability": 0.08,
        "scalability": 0.05, "downside_risk_control": 0.07,
        "cash_efficiency": 0.05, "time_to_cash_efficiency": 0.05,
    }

    def text_field(model: dict[str, Any], key: str, limit: int = 600) -> str | None:
        value = model.get(key)
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError(f"models[].{key} must be text.")
        value = " ".join(value.split())
        if len(value) > limit:
            raise ValueError(f"models[].{key} must contain at most {limit} characters.")
        return value or None

    def score_field(model: dict[str, Any], key: str) -> float | None:
        raw = model.get(key)
        if raw is None:
            return None
        value = _finite_number(raw, f"models[].{key}")
        if not 0 <= value <= 1:
            raise ValueError(f"models[].{key} must be between 0 and 1.")
        return value

    names: set[str] = set()
    results: list[dict[str, Any]] = []
    text_keys = (
        "buyer", "problem", "value_proposition", "monetization",
        "acquisition_channel", "delivery_plan", "validation_experiment",
    )
    numeric_keys = (
        "startup_cash_required", "time_to_first_cash_days",
        "price_per_unit", "variable_cost_per_unit",
        "fixed_cost_per_period", "units_sold_per_period",
    )
    for index, model in enumerate(models):
        if not isinstance(model, dict):
            raise ValueError(f"models[{index}] must be an object.")
        name = text_field(model, "name", 100)
        model_type = text_field(model, "model_type", 80)
        if not name or not model_type:
            raise ValueError(f"models[{index}] requires a non-empty name and model_type.")
        if name.casefold() in names:
            raise ValueError("Business model names must be unique, ignoring case.")
        names.add(name.casefold())

        narrative = {key: text_field(model, key) for key in text_keys}
        evidence_note = text_field(model, "evidence_note", 2000)
        if evidence_note is not None and len(evidence_note) < 20:
            raise ValueError(f"models[{index}].evidence_note must contain at least 20 characters.")
        raw_urls = model.get("evidence_urls", [])
        if not isinstance(raw_urls, list) or len(raw_urls) > 8:
            raise ValueError(f"models[{index}].evidence_urls must contain at most 8 HTTPS URLs.")
        urls = []
        for raw_url in raw_urls:
            if not isinstance(raw_url, str) or len(raw_url) > 2000:
                raise ValueError(f"models[{index}].evidence_urls entries must be HTTPS URLs.")
            try:
                parsed = urlsplit(raw_url.strip())
                _ = parsed.port
            except ValueError as exc:
                raise ValueError(f"models[{index}].evidence_urls entries must be valid HTTPS URLs.") from exc
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError(f"models[{index}].evidence_urls entries must be valid public HTTPS URLs.")
            urls.append(raw_url.strip())

        statuses = {}
        for key, values in allowed.items():
            value = model.get(key)
            if value is not None and (not isinstance(value, str) or value not in values):
                raise ValueError(f"models[{index}].{key} has an unsupported status value.")
            statuses[key] = value
        if statuses["demand_evidence_status"] == "verified" and not urls:
            raise ValueError(f"models[{index}] cannot mark demand evidence verified without at least one source URL.")

        numeric = {}
        for key in numeric_keys:
            raw = model.get(key)
            numeric[key] = _finite_number(raw, f"models[{index}].{key}") if raw is not None else None
        for key in ("startup_cash_required", "time_to_first_cash_days", "variable_cost_per_unit", "fixed_cost_per_period", "units_sold_per_period"):
            if numeric[key] is not None and numeric[key] < 0:
                raise ValueError(f"models[{index}].{key} must not be negative.")
        if numeric["price_per_unit"] is not None and numeric["price_per_unit"] <= 0:
            raise ValueError(f"models[{index}].price_per_unit must be greater than zero.")
        scores = {key: score_field(model, key) for key in ("delivery_feasibility", "repeatability", "scalability", "downside_risk")}

        missing = [key for key, value in narrative.items() if value is None]
        missing.extend(key for key, value in statuses.items() if value is None)
        if evidence_note is None:
            missing.append("evidence_note")
        missing.extend(key for key, value in numeric.items() if value is None)
        missing.extend(key for key, value in scores.items() if value is None)

        legal_status = statuses["legal_platform_status"]
        item = {
            "name": name, "model_type": model_type, **narrative,
            "evidence_note": evidence_note, "evidence_urls": urls,
            **statuses, **numeric, **scores, "currency": currency,
            "period_label": period, "missing_inputs": sorted(set(missing)),
            "readiness_score": None, "score_components": None,
            "unit_economics": None, "eligible_for_validation": False,
            "excluded_from_ranking": True,
        }
        if legal_status == "blocked":
            item["status"] = "blocked"
            item["hold_reasons"] = ["Legal or platform rules were explicitly marked as blocked."]
            results.append(item)
            continue
        if missing:
            item["status"] = "incomplete"
            item["hold_reasons"] = ["Material business, evidence, delivery, risk, cash, timing or unit-economics inputs are missing."]
            results.append(item)
            continue

        economics_args = {
            "price_per_unit": numeric["price_per_unit"],
            "variable_cost_per_unit": numeric["variable_cost_per_unit"],
            "fixed_cost_per_period": numeric["fixed_cost_per_period"],
            "units_sold_per_period": numeric["units_sold_per_period"],
            "currency": currency,
        }
        for optional in ("units_per_customer_per_period", "customer_acquisition_cost", "customer_lifetime_periods"):
            if model.get(optional) is not None:
                economics_args[optional] = model[optional]
        economics = analyze_business_unit_economics(economics_args)
        margin_score = max(0.0, min(1.0, economics["unit_economics"]["contribution_margin_percent"] / 100.0))
        be_units = economics["period_economics"]["break_even_units"]
        if be_units is None:
            be_coverage = 0.0
        elif be_units == 0:
            be_coverage = 1.0
        else:
            be_coverage = max(0.0, min(1.0, numeric["units_sold_per_period"] / be_units))
        unit_score = 0.6 * margin_score + 0.4 * be_coverage
        item["unit_economics"] = economics
        item["_score_data"] = {
            "demand_evidence": mapped["demand_evidence_status"][statuses["demand_evidence_status"]],
            "buyer_validation": mapped["buyer_validation_status"][statuses["buyer_validation_status"]],
            "acquisition_channel": mapped["acquisition_channel_status"][statuses["acquisition_channel_status"]],
            "delivery_feasibility": scores["delivery_feasibility"],
            "unit_economics": unit_score,
            "repeatability": scores["repeatability"],
            "scalability": scores["scalability"],
            "downside_risk_control": 1.0 - scores["downside_risk"],
        }
        item["status"] = "validation_candidate" if legal_status == "cleared" else "hold_for_legal_review"
        item["eligible_for_validation"] = legal_status == "cleared"
        item["excluded_from_ranking"] = legal_status != "cleared"
        holds = []
        if legal_status == "review_required":
            holds.append("Complete the required legal/platform review before external validation.")
        elif legal_status == "unknown":
            holds.append("Legal/platform status is unknown; resolve it before external validation.")
        if statuses["demand_evidence_status"] != "verified":
            holds.append("Demand evidence is not yet verified.")
        if statuses["buyer_validation_status"] not in {"paid_customer", "signed_commitment"}:
            holds.append("No paid customer or signed buyer commitment is recorded.")
        if statuses["acquisition_channel_status"] != "repeatable":
            holds.append("A repeatable acquisition channel has not been demonstrated.")
        if not economics["period_economics"]["break_even_reached"]:
            holds.append("Supplied sales-volume assumptions do not reach modeled operating break-even.")
        item["hold_reasons"] = holds
        results.append(item)

    scored = [
        item for item in results
        if item["status"] in {"validation_candidate", "hold_for_legal_review"}
        and item.get("_score_data") is not None
    ]
    if scored:
        cash = [item["startup_cash_required"] for item in scored]
        time = [item["time_to_first_cash_days"] for item in scored]
        cmin, cmax = min(cash), max(cash)
        tmin, tmax = min(time), max(time)
        for item in scored:
            cash_score = 1.0 if cmin == cmax else (cmax - item["startup_cash_required"]) / (cmax - cmin)
            time_score = 1.0 if tmin == tmax else (tmax - item["time_to_first_cash_days"]) / (tmax - tmin)
            components = {
                **item["_score_data"],
                "cash_efficiency": cash_score,
                "time_to_cash_efficiency": time_score,
            }
            total = sum(components[key] * weights[key] for key in weights)
            item["score_components"] = {
                key: {
                    "score": round(components[key], 6),
                    "weight": weights[key],
                    "weighted_points": round(components[key] * weights[key] * 100.0, 6),
                }
                for key in weights
            }
            item["readiness_score"] = round(total * 100.0, 4)
            item.pop("_score_data", None)
    else:
        for item in results:
            item.pop("_score_data", None)

    ranked = [
        item for item in results
        if item["status"] == "validation_candidate" and item["readiness_score"] is not None
    ]
    ranked.sort(key=lambda item: item["readiness_score"], reverse=True)
    ranking = []
    prior_score = None
    prior_rank = 0
    for index, item in enumerate(ranked, start=1):
        score = item["readiness_score"]
        rank = prior_rank if score == prior_score else index
        ranking.append({"rank": rank, "name": item["name"], "readiness_score": score})
        prior_score, prior_rank = score, rank

    return {
        "status": "compared",
        "currency": currency,
        "period_label": period,
        "models": results,
        "ranked_by_readiness": ranking,
        "scoring_weights": weights,
        "comparison_basis": (
            "All options use one currency and operating period. Cash and time efficiency are relative only within this submitted set; "
            "unit contribution margin and break-even use the explicit volume/cost assumptions provided for each model. "
            "Only models marked legally/platform clear are ranked. Equal displayed scores share a rank."
        ),
        "score_interpretation": (
            "The readiness score is a weighted prioritization heuristic, not a probability of success, expected return, demand forecast, "
            "financial recommendation or authorization. Unknown statuses score as zero only when explicitly supplied as unknown; "
            "missing material inputs leave that model unscored."
        ),
        "limitations": [
            "Every numeric input is a supplied assumption; the function does not infer customers, traffic, sales, conversions, churn, market size or future cash receipts.",
            "Relative cash/time scores depend on the other models submitted in this comparison and should not be compared across separate runs.",
            "Unit economics omit taxes, financing, refunds, working capital, owner compensation, one-off costs and payment fees unless included in supplied values.",
            "A validation candidate is not permission to contact buyers, publish content, accept commitments, buy inventory, subscribe, invest, spend money, or make external changes.",
            "The tool does not forecast revenue, guarantee profit, issue invoices, execute payments, or verify received cash.",
        ],
    }


def analyze_affiliate_marketing_economics(arguments: dict[str, Any]) -> dict[str, Any]:
    """Model a supplied affiliate funnel, commission economics and break-even.

    All traffic and conversion inputs are assumptions supplied by the caller.
    Fractional funnel counts represent expected values, not literal people or
    guaranteed orders. This function does not publish links, buy traffic, or
    execute affiliate transactions.
    """
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")

    sessions = _finite_number(arguments.get("sessions_per_period"), "sessions_per_period")
    click_through_rate = _finite_number(arguments.get("click_through_rate"), "click_through_rate")
    conversion_rate = _finite_number(arguments.get("conversion_rate"), "conversion_rate")
    average_order_value = _finite_number(arguments.get("average_order_value"), "average_order_value")
    commission_rate = _finite_number(arguments.get("commission_rate"), "commission_rate")
    approval_rate = _finite_number(arguments.get("commission_approval_rate", 1), "commission_approval_rate")
    traffic_cost_per_session = _finite_number(
        arguments.get("traffic_cost_per_session", 0),
        "traffic_cost_per_session",
    )
    fixed_cost = _finite_number(arguments.get("fixed_cost_per_period", 0), "fixed_cost_per_period")

    if sessions < 0:
        raise ValueError("sessions_per_period must not be negative.")
    for field, rate in (
        ("click_through_rate", click_through_rate),
        ("conversion_rate", conversion_rate),
        ("commission_rate", commission_rate),
        ("commission_approval_rate", approval_rate),
    ):
        if not 0 <= rate <= 1:
            raise ValueError(f"{field} must be between zero and one.")
    if average_order_value <= 0:
        raise ValueError("average_order_value must be greater than zero.")
    if traffic_cost_per_session < 0:
        raise ValueError("traffic_cost_per_session must not be negative.")
    if fixed_cost < 0:
        raise ValueError("fixed_cost_per_period must not be negative.")

    raw_currency = arguments.get("currency")
    if raw_currency is not None and not isinstance(raw_currency, str):
        raise ValueError("currency must be a short alphanumeric label.")
    currency = (raw_currency or "").strip().upper()
    if len(currency) > 12 or (currency and not currency.replace("-", "").isalnum()):
        raise ValueError("currency must be a short alphanumeric label.")

    def bounded_amount(value: float, field: str) -> float:
        if not math.isfinite(value) or abs(value) > _MAX_ABSOLUTE_AMOUNT:
            raise ValueError(f"Derived {field} exceeds the supported finite amount.")
        return value

    clicks = bounded_amount(sessions * click_through_rate, "expected clicks")
    conversions = bounded_amount(clicks * conversion_rate, "expected conversions")
    order_sales = bounded_amount(conversions * average_order_value, "estimated order sales")
    gross_commissions = bounded_amount(order_sales * commission_rate, "gross commissions")
    approved_commissions = bounded_amount(
        gross_commissions * approval_rate,
        "approved commissions",
    )
    traffic_costs = bounded_amount(
        sessions * traffic_cost_per_session,
        "traffic costs",
    )
    total_costs = bounded_amount(traffic_costs + fixed_cost, "total costs")
    operating_profit = bounded_amount(
        approved_commissions - total_costs,
        "operating profit",
    )
    contribution_per_session = bounded_amount(
        click_through_rate
        * conversion_rate
        * average_order_value
        * commission_rate
        * approval_rate
        - traffic_cost_per_session,
        "per-session contribution",
    )

    if fixed_cost == 0:
        break_even_sessions = 0
    elif contribution_per_session > 0:
        break_even_ratio = fixed_cost / contribution_per_session
        if not math.isfinite(break_even_ratio) or break_even_ratio > _MAX_ABSOLUTE_AMOUNT:
            raise ValueError("Derived break-even sessions exceed the supported finite range.")
        break_even_sessions = math.ceil(break_even_ratio)
    else:
        break_even_sessions = None

    earnings_per_click = approved_commissions / clicks if clicks > 0 else None
    commission_per_conversion = average_order_value * commission_rate * approval_rate
    operating_margin_percent = (
        operating_profit / approved_commissions * 100
        if approved_commissions > 0
        else None
    )
    roi_percent = operating_profit / total_costs * 100 if total_costs > 0 else None
    for value, field in (
        (earnings_per_click, "earnings per click"),
        (commission_per_conversion, "commission per conversion"),
        (operating_margin_percent, "operating profit margin percentage"),
        (roi_percent, "return on marketing and fixed costs percentage"),
    ):
        if value is not None and not math.isfinite(value):
            raise ValueError(f"Derived {field} exceeds the supported finite range.")

    return {
        "status": "modeled",
        "currency": currency or None,
        "funnel": {
            "sessions": sessions,
            "click_through_rate_percent": round(click_through_rate * 100, 8),
            "expected_clicks": round(clicks, 8),
            "click_to_conversion_rate_percent": round(conversion_rate * 100, 8),
            "expected_conversions": round(conversions, 8),
        },
        "commission_economics": {
            "average_order_value": average_order_value,
            "commission_rate_percent": round(commission_rate * 100, 8),
            "commission_approval_rate_percent": round(approval_rate * 100, 8),
            "earnings_per_click": round(earnings_per_click, 8) if earnings_per_click is not None else None,
            "approved_commission_per_conversion": round(commission_per_conversion, 8),
        },
        "period_economics": {
            "estimated_order_sales": round(order_sales, 8),
            "gross_commissions": round(gross_commissions, 8),
            "approved_commissions": round(approved_commissions, 8),
            "traffic_costs": round(traffic_costs, 8),
            "fixed_costs": fixed_cost,
            "total_costs": round(total_costs, 8),
            "operating_profit": round(operating_profit, 8),
            "operating_profit_margin_percent": (
                round(operating_margin_percent, 8)
                if operating_margin_percent is not None
                else None
            ),
            "return_on_costs_percent": round(roi_percent, 8) if roi_percent is not None else None,
            "contribution_per_session": round(contribution_per_session, 8),
            "break_even_sessions": break_even_sessions,
            "break_even_reached": operating_profit >= 0,
        },
        "assumptions": {
            "traffic_and_conversion_metrics_are_user_supplied": True,
            "fractional_funnel_counts_are_expected_values": True,
            "commission_is_applied_to_estimated_order_sales": True,
            "approval_rate_adjusts_gross_commissions_for_reversals_or_disapprovals": True,
            "traffic_cost_is_per_session_and_fixed_costs_apply_once_per_period": True,
            "break_even_sessions_are_rounded_up_to_whole_sessions": True,
            "currency_is_a_label_not_a_conversion": True,
        },
        "interpretation": (
            "These are deterministic outputs from the supplied affiliate traffic, conversion, "
            "order-value, commission, approval, and cost assumptions. They are not actual affiliate "
            "network earnings. This is not a forecast or evidence that a program will approve or pay commissions."
        ),
        "limitations": [
            "No traffic volume, click-through, conversion, product price, attribution, or customer demand is forecast.",
            "Network-specific attribution windows, cookie loss, commission tiers, caps, reversals, refund timing, taxes, and payment thresholds are excluded unless reflected in supplied assumptions.",
            "Fractional clicks and conversions are expected-value calculations and do not represent literal completed transactions.",
            "This calculation does not create or publish affiliate links, buy advertising, join a program, invoice, charge, or transfer funds.",
            "Actual approval and payout status must be verified against the relevant affiliate network records.",
        ],
    }



def analyze_affiliate_campaign_performance(arguments: dict[str, Any]) -> dict[str, Any]:
    """Reconcile actual affiliate campaign counts, commissions, costs and cash."""
    if not isinstance(arguments, dict):
        raise ValueError("Arguments must be an object.")

    def actual_count(field: str) -> int:
        value = _finite_number(arguments.get(field), field)
        if value < 0 or not value.is_integer():
            raise ValueError(f"{field} must be a non-negative whole-number count.")
        return int(value)

    sessions = actual_count("sessions")
    clicks = actual_count("clicks")
    conversions = actual_count("conversions")
    orders = actual_count("orders")
    order_sales = _finite_number(arguments.get("attributed_order_sales"), "attributed_order_sales")
    gross = _finite_number(arguments.get("gross_commissions"), "gross_commissions")
    approved = _finite_number(arguments.get("approved_commissions"), "approved_commissions")
    paid_raw = arguments.get("paid_commissions")
    paid = _finite_number(paid_raw, "paid_commissions") if paid_raw is not None else None
    traffic_costs = _finite_number(arguments.get("traffic_costs", 0), "traffic_costs")
    fixed_costs = _finite_number(arguments.get("fixed_costs", 0), "fixed_costs")

    for field, value in (
        ("attributed_order_sales", order_sales), ("gross_commissions", gross),
        ("approved_commissions", approved), ("traffic_costs", traffic_costs),
        ("fixed_costs", fixed_costs),
    ):
        if value < 0:
            raise ValueError(f"{field} must not be negative.")
    if paid is not None and paid < 0:
        raise ValueError("paid_commissions must not be negative.")
    if approved > gross:
        raise ValueError("approved_commissions must not exceed gross_commissions.")
    if paid is not None and paid > approved:
        raise ValueError("paid_commissions must not exceed approved_commissions for the same cohort.")
    if orders == 0 and order_sales > 0:
        raise ValueError("attributed_order_sales must be zero when orders is zero.")

    raw_currency = arguments.get("currency")
    if raw_currency is not None and not isinstance(raw_currency, str):
        raise ValueError("currency must be a short alphanumeric label.")
    currency = (raw_currency or "").strip().upper()
    if len(currency) > 12 or (currency and not currency.replace("-", "").isalnum()):
        raise ValueError("currency must be a short alphanumeric label.")

    def bounded_amount(value: float, field: str) -> float:
        if not math.isfinite(value) or abs(value) > _MAX_ABSOLUTE_AMOUNT:
            raise ValueError(f"Derived {field} exceeds the supported finite amount.")
        return value

    total_costs = bounded_amount(traffic_costs + fixed_costs, "total costs")
    operating_profit = bounded_amount(approved - total_costs, "operating profit")
    cash_result = bounded_amount(paid - total_costs, "cash result") if paid is not None else None
    unpaid_approved = bounded_amount(approved - paid, "unpaid approved commissions") if paid is not None else None

    ctr = clicks / sessions * 100 if sessions else None
    conversion_rate = conversions / clicks * 100 if clicks else None
    average_order_value = order_sales / orders if orders else None
    commission_rate = gross / order_sales * 100 if order_sales else None
    approval_rate = approved / gross * 100 if gross else None
    payout_rate = paid / approved * 100 if paid is not None and approved else None
    gross_epc = gross / clicks if clicks else None
    approved_epc = approved / clicks if clicks else None
    paid_epc = paid / clicks if paid is not None and clicks else None
    cost_per_click = traffic_costs / clicks if clicks else None
    cost_per_conversion = traffic_costs / conversions if conversions else None
    approved_per_thousand_sessions = approved / sessions * 1000 if sessions else None
    operating_margin = operating_profit / approved * 100 if approved else None
    roi = operating_profit / total_costs * 100 if total_costs else None
    cash_roi = cash_result / total_costs * 100 if cash_result is not None and total_costs else None
    contribution_per_session = (approved - traffic_costs) / sessions if sessions else None

    if fixed_costs == 0:
        break_even_sessions = 0 if contribution_per_session is not None and contribution_per_session >= 0 else None
    elif contribution_per_session is not None and contribution_per_session > 0:
        break_even_ratio = fixed_costs / contribution_per_session
        if not math.isfinite(break_even_ratio) or break_even_ratio > _MAX_ABSOLUTE_AMOUNT:
            raise ValueError("Derived break-even sessions exceed the supported finite range.")
        break_even_sessions = math.ceil(break_even_ratio)
    else:
        break_even_sessions = None

    derived = (
        (ctr, "click-through rate"), (conversion_rate, "click-to-conversion rate"),
        (average_order_value, "average order value"), (commission_rate, "gross commission rate"),
        (approval_rate, "commission approval rate"), (payout_rate, "commission payout rate"),
        (gross_epc, "gross earnings per click"), (approved_epc, "approved earnings per click"),
        (paid_epc, "paid earnings per click"), (cost_per_click, "cost per click"),
        (cost_per_conversion, "cost per conversion"),
        (approved_per_thousand_sessions, "approved revenue per thousand sessions"),
        (operating_margin, "operating profit margin"), (roi, "return on costs"),
        (cash_roi, "cash return on costs"), (contribution_per_session, "contribution per session"),
    )
    for value, field in derived:
        if value is not None and not math.isfinite(value):
            raise ValueError(f"Derived {field} exceeds the supported finite range.")

    return {
        "status": "observed",
        "data_basis": "actual_reported_metrics",
        "currency": currency or None,
        "activity": {
            "sessions": sessions, "clicks": clicks, "conversions": conversions,
            "orders": orders, "attributed_order_sales": round(order_sales, 8),
        },
        "funnel_metrics": {
            "click_through_rate_percent": round(ctr, 8) if ctr is not None else None,
            "click_to_conversion_rate_percent": round(conversion_rate, 8) if conversion_rate is not None else None,
            "average_order_value": round(average_order_value, 8) if average_order_value is not None else None,
            "gross_commission_rate_percent": round(commission_rate, 8) if commission_rate is not None else None,
            "cost_per_click": round(cost_per_click, 8) if cost_per_click is not None else None,
            "cost_per_conversion": round(cost_per_conversion, 8) if cost_per_conversion is not None else None,
        },
        "commission_reconciliation": {
            "gross_commissions": round(gross, 8),
            "approved_commissions": round(approved, 8),
            "paid_commissions": round(paid, 8) if paid is not None else None,
            "unpaid_approved_commissions": round(unpaid_approved, 8) if unpaid_approved is not None else None,
            "approval_rate_percent": round(approval_rate, 8) if approval_rate is not None else None,
            "payout_rate_percent": round(payout_rate, 8) if payout_rate is not None else None,
            "gross_earnings_per_click": round(gross_epc, 8) if gross_epc is not None else None,
            "approved_earnings_per_click": round(approved_epc, 8) if approved_epc is not None else None,
            "paid_earnings_per_click": round(paid_epc, 8) if paid_epc is not None else None,
        },
        "period_economics": {
            "traffic_costs": round(traffic_costs, 8), "fixed_costs": round(fixed_costs, 8),
            "total_costs": round(total_costs, 8),
            "operating_profit_on_approved_commissions": round(operating_profit, 8),
            "cash_result_on_paid_commissions": round(cash_result, 8) if cash_result is not None else None,
            "operating_profit_margin_percent": round(operating_margin, 8) if operating_margin is not None else None,
            "return_on_costs_percent": round(roi, 8) if roi is not None else None,
            "cash_return_on_costs_percent": round(cash_roi, 8) if cash_roi is not None else None,
            "approved_commission_per_thousand_sessions": round(approved_per_thousand_sessions, 8) if approved_per_thousand_sessions is not None else None,
            "historical_contribution_per_session": round(contribution_per_session, 8) if contribution_per_session is not None else None,
            "break_even_sessions_at_observed_unit_economics": break_even_sessions,
            "break_even_reached_on_approved_commissions": operating_profit >= 0,
            "cash_positive_on_paid_commissions": cash_result >= 0 if cash_result is not None else None,
        },
        "assumptions": {
            "counts_are_actual_non_negative_whole_numbers": True,
            "all_activity_commissions_and_costs_share_one_attribution_cohort": True,
            "all_currency_amounts_use_one_currency": True,
            "approved_commissions_are_not_cash_until_paid": True,
            "break_even_sessions_extrapolate_the_observed_cohort_only": True,
        },
        "interpretation": (
            "This reconciles actual metrics supplied for one affiliate reporting cohort. "
            "Operating profit uses approved commissions; cash result uses only paid commissions. "
            "Neither is a forecast, and an unpaid approved balance is not cash received."
        ),
        "limitations": [
            "The tool does not connect to an affiliate network, fetch statements, validate attribution, or confirm that supplied metrics are genuine.",
            "Refunds, attribution windows, cross-device tracking, clawbacks, taxes, payout holds, minimum payout thresholds, and foreign-exchange effects must be reflected in the supplied cohort or evaluated separately.",
            "Break-even sessions reuse the supplied cohort's blended economics as a sensitivity measure, not a traffic or earnings forecast.",
            "This calculation does not create or publish affiliate links, buy traffic, join a program, send invoices, charge customers, or execute a payout.",
        ],
    }

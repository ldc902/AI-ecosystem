"""General-purpose discovery and evaluation of lawful income opportunities.

Opportunity scoring is decision support, not proof of earnings, investment advice,
or authorization to perform an external action.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any


INCOME_ACTIVITY_CATEGORIES = (
    ("employment", ("job", "employment", "salary", "wage", "remote work", "part-time", "full-time", "side hustle")),
    ("freelance_and_contracts", ("freelance", "contract", "client work", "consulting", "gig", "task work", "freelancer")),
    ("paid_tasks_and_bounties", ("paid task", "microtask", "bounty", "bug bounty", "challenge", "commissioned task")),
    ("professional_services", ("service", "tutoring", "teaching", "translation", "design", "development", "writing", "support")),
    ("digital_products_and_software", ("digital product", "software", "saas", "app", "template", "plugin", "api", "ebook")),
    ("content_and_royalties", ("content", "creator", "royalty", "royalties", "streaming", "sponsorship", "subscription")),
    ("licensing_and_intellectual_property", ("license", "licensing", "intellectual property", "patent", "stock asset")),
    ("research_and_data", ("paid research", "user study", "survey", "data analysis", "research report", "dataset")),
    ("commerce_and_resale", ("commerce", "resale", "resell", "marketplace", "sell goods", "ecommerce")),
    ("affiliate_and_referrals", ("affiliate", "referral", "lead generation", "referral fee")),
    ("resource_provision", ("compute", "hosting", "infrastructure", "rent equipment", "rent space", "storage", "bandwidth")),
    ("finance_and_investing", ("invest", "investment", "dividend", "interest", "financial market", "asset allocation")),
    ("prizes_and_rewards", ("prize", "reward", "competition", "contest", "cashback", "rewards program")),
)

INCOME_DISCOVERY_PRINCIPLES = (
    "Default to the international market: discover opportunities from foreign employers, "
    "clients, platforms, buyers, research providers, and customers. Do not prioritize home-country " 
    "domestic listings or local-market datasets unless the user explicitly asks for them. "
    "Remote or international does not automatically mean accessible: verify applicant-country "
    "eligibility, residency and work restrictions, supported payout countries and rails, currency, "
    "fees, tax obligations, and withdrawal availability from primary sources. Distinguish the "
    "opportunity's market/source country from the user's actual location. "
    "Income generation is broader than business ownership. Consider lawful paid employment, "
    "freelance and contract work, one-off paid tasks and bounties, professional services, "
    "digital products and software, content and royalties, licensing, paid research and "
    "permitted data work, commerce, affiliate and referral work, resource provision, and "
    "other legitimate opportunities discovered from current evidence.",
    "Do not force every opportunity into a business model. Compare the actual work, eligibility, "
    "skills, deliverables, payer, payment terms, time to payment, costs, fees, and downside.",
    "Prefer opportunities that can be verified and completed with available capabilities. "
    "Do not claim an opportunity is available, a user is eligible, or a payer is trustworthy "
    "without evidence from the relevant source.",
    "Distinguish gross advertised compensation, expected compensation, earned amounts, "
    "approved amounts, and cash actually received. Report net estimates separately from "
    "verified realized income.",
    "Consider both independent execution and ecosystem collaboration. Delegate only when it "
    "improves quality, speed, coverage, or feasibility, and account for agent/provider costs.",
    "Reject unlawful, deceptive, exploitative, fraudulent, prohibited, or platform-terms-violating "
    "methods. Never fabricate identity, credentials, reviews, work evidence, traffic, or transactions.",
    "A positive opportunity score is not authorization. Purchases, paid subscriptions, investments, "
    "financial transfers, external commitments, publication, and messages remain subject to the "
    "original task intent, tool permissions, budget limits, and required approvals.",
)


def classify_income_activity_categories(task: str) -> list[str]:
    """Identify potentially relevant income categories without restricting discovery."""
    text = re.sub(r"\s+", " ", str(task or "")).casefold()
    if not text:
        return []
    return [
        category
        for category, terms in INCOME_ACTIVITY_CATEGORIES
        if any(term in text for term in terms)
    ]


def evaluate_income_opportunity(opportunity: Mapping[str, Any]) -> dict[str, Any]:
    """Calculate a transparent risk-adjusted opportunity estimate.

    Required monetary inputs are non-negative. Probability and risk inputs are
    bounded to [0, 1]. Estimated net excludes taxes unless supplied as a cost.
    """
    if not isinstance(opportunity, Mapping):
        raise TypeError("opportunity must be a mapping")

    def number(name: str, default: float | None = None) -> float:
        raw = opportunity.get(name, default)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError(f"{name} must be a number")
        try:
            value = float(raw)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a finite, representable number") from exc
        if not math.isfinite(value):
            raise ValueError(f"{name} must be a finite, representable number")
        if value < 0:
            raise ValueError(f"{name} must be non-negative")
        return value

    def probability(name: str, default: float) -> float:
        value = number(name, default)
        if value > 1:
            raise ValueError(f"{name} must be between 0 and 1")
        return value

    gross = number("gross_payout")
    direct_cost = number("direct_cost", 0.0)
    platform_fees = number("platform_fees", 0.0)
    hours = number("estimated_hours")
    if hours <= 0:
        raise ValueError("estimated_hours must be greater than zero")
    success_probability = probability("success_probability", 1.0)
    payment_reliability = probability("payment_reliability", 0.5)
    execution_feasibility = probability("execution_feasibility", 0.5)
    downside_risk = probability("downside_risk", 0.5)

    expected_gross = gross * success_probability
    expected_net = expected_gross - direct_cost - platform_fees
    risk_adjusted_net = expected_net * payment_reliability * (1.0 - downside_risk)
    risk_adjusted_hourly = risk_adjusted_net / hours
    if not all(math.isfinite(value) for value in (
        expected_gross,
        expected_net,
        risk_adjusted_net,
        risk_adjusted_hourly,
    )):
        raise ValueError(
            "Opportunity inputs produce an estimate outside the supported finite numeric range."
        )
    compliant = (
        opportunity.get("lawful", True) is True
        and opportunity.get("platform_compliant", True) is True
    )
    feasible = execution_feasibility > 0 and compliant
    return {
        "name": str(opportunity.get("name") or "Unnamed opportunity")[:160],
        "category": str(opportunity.get("category") or "unspecified")[:80],
        "expected_gross": round(expected_gross, 2),
        "estimated_net_before_tax": round(expected_net, 2),
        "risk_adjusted_net_estimate": round(risk_adjusted_net, 2),
        "risk_adjusted_hourly_estimate": round(risk_adjusted_hourly, 2),
        "success_probability": success_probability,
        "payment_reliability": payment_reliability,
        "execution_feasibility": execution_feasibility,
        "downside_risk": downside_risk,
        "estimated_hours": hours,
        "compliant": compliant,
        "feasible": feasible,
        "eligible_for_consideration": feasible and expected_net > 0,
        "actual_income_verified": False,
        "score_is_not_authorization": True,
    }


def is_income_related_task(task: str) -> bool:
    """Recognize income goals while avoiding accidental media-title matches."""
    text = re.sub(r"\s+", " ", str(task or "")).casefold()
    explicit_intent = (
        "earn money", "make money", "generate income", "increase income", "grow income",
        "income opportunities", "income stream", "income source", "income generation",
        "get paid", "paid work", "monetiz", "side hustle", "earn extra", "extra income",
        "paid opportunity", "paid opportunit", "earnings opportunity",
        "generate revenue", "increase revenue", "grow revenue", "revenue generation",
        "generate profit", "increase profit", "grow profit",
        "start a business", "launch a business", "build a business",
        "business idea", "business ideas", "business opportunity", "business opportunities",
        "start a saas", "launch a saas", "build a saas",
    )
    media_reference = bool(re.search(
        r"\b(?:film|films|movie|movies|documentary|documentaries|book|books|dvd|poster|"
        r"director|distributor|soundtrack|cast|watch|streaming)\b",
        text,
    ))
    media_information_request = bool(re.search(
        r"\b(?:summari[sz]e|summary|review|watch|stream|who directed|director|cast|"
        r"distributor|soundtrack|plot|release year|poster|dvd|tell me about|information about)\b",
        text,
    ))
    explicit_media_monetization = bool(re.search(
        r"\b(?:make|earn)\s+money\s+(?:from|with|by)\b|\b(?:monetiz|sell|license|publish)\w*\b",
        text,
    ))
    # Category extraction is intentionally broad for routing and discovery.
    # It must not make every task mentioning a plugin, a service, or an
    # investment look like a request to earn money.
    income_activity_signals = (
        "find a job", "find jobs", "looking for a job", "looking for jobs",
        "need a job", "job search", "job listing", "job opening", "job opportunity",
        "job opportunities", "remote job", "remote jobs", "apply for a job",
        "apply for jobs", "employment opportunities", "find employment",
        "salary", "wage", "remote work", "part-time", "full-time", "side hustle",
        "freelance", "freelancer", "contract work", "client work", "consulting gig",
        "paid task", "microtask", "bounty", "paid research", "user study",
        "paid survey", "paid testing", "affiliate program", "affiliate marketing",
        "affiliate revenue", "referral fee", "referral program", "royalty income",
        "royalties", "resell", "resale", "ecommerce", "e-commerce", "online store",
        "sell goods", "lead generation", "dividend income", "interest income",
        "investment income", "rental income", "rent out", "paid tutoring",
        "commission-based work", "commissioned project", "commissioned task",
        "digital product to sell", "sell software", "sell an app", "saas business",
    )
    has_income_activity = any(
        phrase in text for phrase in income_activity_signals
    )
    if (
        media_reference
        and media_information_request
        and not explicit_media_monetization
        and not has_income_activity
    ):
        return False
    return has_income_activity or any(
        phrase in text for phrase in explicit_intent
    )


def is_business_building_income_task(task: str) -> bool:
    """Identify broad income goals that may create a new private business artifact.

    Explicit employment, freelance, paid-task and contract requests stay on the
    paid-work path. Other recognized income goals may create a new private
    validation/product bundle, but this never authorizes external commercial
    activity or revision of an existing product.
    """
    normalized = " ".join(str(task or "").split())
    if not is_income_related_task(normalized):
        return False
    explicit_paid_work = bool(re.search(
        r"\b(?:job|jobs|employment|salary|wage|freelance|freelancer|contract work|"
        r"client work|paid work|paid tasks?|microtasks?|bount(?:y|ies)|paid research|paid testing)\b",
        normalized,
        re.IGNORECASE,
    ))
    return not explicit_paid_work


def build_income_research_query(
    task: str,
    proposed_query: str | None = None,
    *,
    max_chars: int = 1400,
) -> str:
    """Anchor income searches to actionable opportunities instead of title matches."""
    normalized_task = " ".join(str(task or "").split())
    normalized_query = " ".join(str(proposed_query or "").split()) or normalized_task
    if not normalized_query:
        return ""

    # A research model may latch onto an ambiguous documentary or book title.
    # Keep media-related directions only when they describe actual paid work or
    # monetization (jobs, licensing, sales, commissions, and similar activity).
    media_query = bool(re.search(
        r"\b(?:film|films|movie|movies|documentary|documentaries|book|books|dvd|poster|"
        r"director|distributor|soundtrack|cast|awards?)\b",
        normalized_query,
        re.IGNORECASE,
    ))
    media_income_activity = bool(re.search(
        r"\b(?:job|jobs|employment|salary|wage|paid|freelance|contract work|client work|"
        r"bounty|affiliate|royalt\w*|licens\w*|sell|selling|monetiz\w*|marketplace|"
        r"customer|commission|payout|make money from|earn money from)\b",
        normalized_query,
        re.IGNORECASE,
    ))
    if media_query and not media_income_activity:
        normalized_query = normalized_task
    if type(max_chars) is not int or max_chars < 800:
        raise ValueError("max_chars must be an integer of at least 800.")
    max_chars = min(max_chars, 1800)
    explicit_paid_work_request = bool(re.search(
        r"\b(?:job|jobs|employment|salary|wage|freelance|freelancer|contract work|"
        r"client work|paid work|paid tasks?|microtasks?|bount(?:y|ies)|paid research|paid testing)\b",
        f"{normalized_task} {normalized_query}",
        re.IGNORECASE,
    ))
    if explicit_paid_work_request:
        guidance = (
            "Find actionable, lawful, current paid-work opportunities because the user explicitly "
            "requested employment, contracts, freelance work, paid tasks, or research. Verify the "
            "specific work, buyer or payer, eligibility, deliverables, compensation, fees, payout "
            "methods, time to payment, effort, and material risks from primary sources. Do not treat "
            "multiple job boards as diversified business models. Where relevant, also compare a "
            "product, service, commerce, licensing, or partnership path."
        )
    else:
        guidance = (
            "Find actionable, lawful, current business and revenue opportunities. Do not default to "
            "job boards or treat several employment listings as a diversified strategy. Compare materially "
            "different paths such as software or SaaS, apps and APIs, digital products, productized "
            "services, commerce and distribution, marketplace or brokerage models, affiliate and "
            "business partnerships, content and licensing, and resource provision. Verify a real buyer "
            "and demand evidence, the first-sale or first-contract path, monetization method, acquisition "
            "channel, costs and fees, contribution margin, required capabilities, time to cash, payout "
            "availability, and legal or platform risks. Label unvalidated ideas as hypotheses, not "
            "available opportunities."
        )
    prefix = f"User income goal: {normalized_task[:350]}. "
    if normalized_query.casefold() != normalized_task.casefold():
        prefix += f"Research direction: {normalized_query[:350]}. "
    budget = max(0, max_chars - len(guidance))
    return (prefix[:budget] + guidance)[:max_chars]


def build_income_discovery_contract(task: str) -> str:
    """Build a compact, task-anchored prompt for broad income discovery."""
    categories = classify_income_activity_categories(task)
    relevant = ", ".join(categories) if categories else (
        "discover relevant categories from the task and current evidence; do not limit the search"
    )
    discovery_contract = "\n".join((
        "Autonomous income discovery and evaluation (not limited to business ownership)",
        *[f"- {principle}" for principle in INCOME_DISCOVERY_PRINCIPLES],
        f"Potentially relevant income categories: {relevant}. This is a discovery hint, not an allowlist.",
        "Default discovery geography: international opportunities and foreign markets, not "
        "home-country domestic opportunities or local-market datasets unless explicitly requested. "
        "For each candidate, capture: source and evidence; source/market country; applicant-country "
        "eligibility; cross-border work restrictions; payout country and supported payment rails; "
        "activity and deliverable; eligibility; payer and payment terms; gross payout; "
        "probability of success; direct costs and fees; "
        "time required; payment reliability; downside and compliance risks; required capabilities; "
        "whether the agent can do it alone or should delegate; and the next authorized step.",
        "Rank candidates using transparent expected net, risk-adjusted net, hourly estimate, "
        "time-to-payment, feasibility, and evidence quality. Do not optimize for gross payout alone.",
        "Keep advertised, estimated, earned, approved, and received amounts distinct. "
        "Only mark actual income verified when supported by trustworthy payment or account evidence.",
    ))
    strategy_contract = build_revenue_strategy_contract(task)
    return (discovery_contract + "\n\n" + strategy_contract)[:10000]


def build_revenue_strategy_contract(task: str) -> str:
    """Build diversified business-model planning requirements for income tasks."""
    normalized = " ".join(str(task or "").split())
    explicit_paid_work = bool(re.search(
        r"\b(?:job|jobs|employment|salary|wage|freelance|freelancer|contract work|"
        r"client work|paid work|paid tasks?|microtasks?|bount(?:y|ies)|paid research|paid testing)\b",
        normalized,
        re.IGNORECASE,
    ))
    tracks = [
        "Software and SaaS: identify a narrow recurring problem, a reachable buyer, "
        "a minimum useful product, pricing basis (subscription, usage, or license), "
        "retention/support burden, and the smallest paid pilot.",
        "Digital products and intellectual property: validate buyer intent for a template, "
        "dataset, plugin, API, course, design asset, or other reusable product; verify ownership "
        "rights, differentiation, distribution, and one-time versus recurring pricing.",
        "Productized services: define a specific buyer, painful task, bounded deliverable, "
        "acceptance criteria, delivery time, repeatable workflow, and fixed-scope or retainer economics.",
        "Commerce and distribution: verify lawful supplier access, an actual buyer segment, "
        "landed costs, gross margin, logistics, returns, working-capital exposure, and demand "
        "before recommending inventory or purchases.",
        "Marketplace and brokerage: test both sides of the market, buyer/supplier acquisition, "
        "trust and fulfillment, transaction volume assumptions, fee structure, and dispute risk.",
        "Partnerships, affiliates, content, and licensing: verify audience or channel access, "
        "partner terms, rights to distribute or license, conversion evidence, attribution, "
        "commission/royalty terms, and payout thresholds.",
        "Resources and infrastructure: assess whether lawful capacity such as hosting, compute, "
        "storage, equipment, or specialist infrastructure can be sold or rented, including utilization, "
        "maintenance, energy, support, and capital costs.",
    ]
    if explicit_paid_work:
        tracks.append(
            "Employment and paid contracts: assess the exact role or contract, task requirements, "
            "eligibility, buyer/payer, compensation, payout terms, and time to first payment. Keep "
            "this distinct from owning or building a business."
        )
    lines = [
        "Diversified revenue strategy and business-building contract",
        "For a broad income goal, shortlist 3–5 materially different revenue models instead of "
        "returning only job listings or several variants of the same model. Include at least two "
        "product, asset, service, commerce, platform, or partnership paths when they fit the task. "
        "Paid employment and gig work are valid options, but are not the default and do not count "
        "as multiple forms of business diversification.",
        "Relevant strategy tracks (adapt to the user's actual task; this list is not an allowlist):",
        *[f"- {track}" for track in tracks],
        "For every candidate or proposed business hypothesis, identify: the specific buyer/user; "
        "problem and current alternative; source-backed demand evidence; value proposition; "
        "monetization event and pricing unit; customer acquisition/distribution channel; product or "
        "service to deliver; capabilities, tools and collaborators required; setup and recurring "
        "costs; variable costs and contribution margin; time and milestones to first sale and cash; "
        "competitors and switching barriers; platform, contractual, legal and rights risks; "
        "payout method and settlement conditions; and the next smallest validation experiment.",
        "Separate observed market opportunities from agent-generated business hypotheses. Cite the "
        "original evidence for market claims; label assumptions and unknowns explicitly. Never invent "
        "customers, demand, sales, conversion rates, supplier terms, margins, or capital requirements.",
        "Validate demand before scaling: use the smallest lawful experiment that can produce buyer "
        "evidence (for example a prototype, sample, landing-page test, quoted offer, supplier/buyer "
        "interview plan, or pre-order concept). Do not publish, contact prospects, accept commitments, "
        "buy inventory, subscribe to paid services, invest, or spend budget without the required "
        "authorization and permissions.",
        "Compare options on evidence strength, cash required before revenue, time to first transaction, "
        "net economics, repeatability, scalability, execution feasibility, owner-dependency, and downside. "
        "Unknown inputs remain unknown; do not manufacture a numeric score when material inputs are missing. When at least two models have comparable evidence and unit economics, use evaluate_business_models to compare them on one currency and period. Leave incomplete models unscored and never rank blocked or legally unreviewed models.",
        "Track commercial proof as distinct stages: hypothesis, market evidence, buyer validation, "
        "authorized commitment, delivery, approved receivable, reconciled cash, and verified net profit. "
        "A lead, forecast, listing, proposal, invoice, or model estimate is never received revenue.",
        "Choose an execution plan that can create an actual product, service, or deliverable when tools "
        "permit; do not stop at opportunity lists. State which steps the agent can complete independently "
        "and which require credentials, owner decisions, spending approval, or external authorization.",
    ]
    if not explicit_paid_work:
        lines.extend((
            "Tangible business-building deliverable: after comparing the options, select the smallest "
            "credible product, asset, service, or commerce hypothesis to advance and create at least "
            "one usable, reviewable artifact. Do not finish with opportunity lists, a business-plan-only "
            "answer, or another recommendation to search for work.",
            "Match the artifact to the model: build a runnable narrow prototype or demo for software; "
            "a finished sample/template/plugin or other usable first version for a digital product; "
            "a bounded sample deliverable, reusable templates, checklist and delivery SOP for a "
            "productized service; a product specification, sourcing brief and landed-cost worksheet "
            "for distribution; or a working demo and partner/commission evidence pack for a platform "
            "or partnership model. Keep unsupported buyer demand and commercial assumptions labelled "
            "as hypotheses.",
            "When the private product tool is available, save a NEW private validation bundle with "
            "clear README, buyer/problem/offer brief, dated evidence and assumptions, a measurable "
            "no-spend validation plan, unit-economics assumptions, risks, and the actual prototype, "
            "sample or delivery assets. A broad business/income goal authorizes this internal artifact "
            "creation only; do not revise an existing product unless the user explicitly requested it.",
            "A saved source bundle is not a tested product, a deployed service, buyer validation, a sale "
            "or revenue. Test the artifact where the available sandbox supports it, and state any "
            "remaining setup or external prerequisites. Do not publish, contact buyers or suppliers, "
            "send messages, accept commitments, subscribe, purchase, invest, hold inventory or spend "
            "funds without the required explicit authorization.",
        ))
    else:
        lines.append(
            "For an explicitly requested employment, freelance, paid-task or contract search, prioritize "
            "the actual paid-work deliverables and payout path; do not create an unrelated speculative "
            "business product unless the user separately asks for one."
        )
    return "\n".join(lines)[:8000]



def evaluate_payout_compatibility(assessment: Mapping[str, Any]) -> dict[str, Any]:
    """Fail closed unless source-verified terms support a no-upfront fiat payout.

    The default owner payout routes are Payoneer and bank transfer. This is a
    routing/eligibility assessment only; it never initiates a payment.
    """
    if not isinstance(assessment, Mapping):
        raise TypeError("assessment must be a mapping")

    def text_value(name: str) -> str:
        value = assessment.get(name)
        return " ".join(str(value or "").split()).casefold()

    def result(status: str, reasons: list[str], method: str | None = None) -> dict[str, Any]:
        return {
            "status": status,
            "normalized_method": method,
            "accepted_methods": ["payoneer", "bank_transfer"],
            "reasons": reasons,
            "recommended_for_owner": status == "compatible",
            "actual_income_verified": False,
        }

    if assessment.get("source_verified") is not True:
        return result("unknown", ["source_terms_not_verified"])

    method_text = text_value("payout_method")
    currency = text_value("payout_currency").upper()
    asset_type = text_value("payout_asset_type")
    crypto_assets = {"BTC", "ETH", "USDC", "USDT", "SOL", "DAI", "USDE", "XRP"}
    crypto_method = any(token in method_text for token in ("crypto", "wallet", "usdc", "usdt", "bitcoin", "ethereum", "solana"))
    if (
        asset_type == "crypto"
        or currency in crypto_assets
        or crypto_method
        or assessment.get("requires_crypto_wallet") is True
        or assessment.get("requires_network_gas") is True
    ):
        return result("incompatible", ["crypto_or_network_wallet_payout_not_supported"])

    if not method_text:
        return result("unknown", ["payout_method_not_published"])

    normalized_method: str | None = None
    if "payoneer" in method_text:
        normalized_method = "payoneer"
    elif any(token in method_text for token in (
        "bank transfer", "bank wire", "wire transfer", "bank account",
        "direct deposit", "local funds transfer", "ach", "sepa", "swift",
    )):
        normalized_method = "bank_transfer"

    if normalized_method is None:
        return result("incompatible", ["payout_method_not_in_owner_supported_routes"])

    upfront_cost = assessment.get("upfront_cost")
    if isinstance(upfront_cost, bool):
        raise ValueError("upfront_cost must be a finite non-negative number.")
    if not isinstance(upfront_cost, (int, float)):
        return result("unknown", ["upfront_cost_not_verified"], normalized_method)
    try:
        normalized_cost = float(upfront_cost)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError("upfront_cost must be a finite non-negative number.") from exc
    if not math.isfinite(normalized_cost) or normalized_cost < 0:
        raise ValueError("upfront_cost must be a finite non-negative number.")
    if normalized_cost > 0:
        return result("incompatible", ["upfront_payment_required"], normalized_method)

    return result("compatible", ["source_verified_fiat_route", "zero_upfront_cost"], normalized_method)

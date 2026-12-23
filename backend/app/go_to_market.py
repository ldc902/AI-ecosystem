"""Build evidence-aware, multi-channel go-to-market packs for private products.

The builder creates internal planning and sales-enablement artifacts only. It
never publishes, contacts customers, commits spend, or records commercial proof.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from typing import Any


BUSINESS_MODELS = {
    "saas", "digital_product", "productized_service", "ecommerce",
    "marketplace", "licensing", "affiliate", "professional_service", "other",
}
PRICING_MODELS = {
    "subscription", "one_time", "usage_based", "commission", "quote",
    "freemium", "free_trial", "unknown",
}

CHANNELS: dict[str, dict[str, Any]] = {
    "search_content": {
        "name": "Search and educational content",
        "purpose": "Capture buyers who are already searching for a solution to the stated problem.",
        "steps": [
            "Research real search intent and competing solution pages before choosing topics; search volume and ranking difficulty are currently unknown.",
            "Create one problem-specific landing page and two genuinely useful supporting resources.",
            "Add analytics for qualified visits and the chosen conversion event before publishing.",
            "Review search queries and qualified conversion quality before expanding the content set.",
        ],
        "assets": ["Landing page", "Problem-to-solution article", "Comparison or implementation guide", "Analytics event map"],
        "metrics": ["Qualified organic visits", "Landing-page conversion rate", "Qualified enquiries or trial starts"],
        "guardrail": "Do not claim rankings, traffic volume, customer outcomes, or performance benchmarks without measured evidence.",
        "fit": {
            "saas": "Useful for high-intent software problem searches and comparison queries.",
            "digital_product": "Useful when the product solves a clearly searchable task or learning need.",
            "productized_service": "Useful for service pages that target a specific operational problem.",
            "professional_service": "Useful for expertise-led pages with a narrow service scope.",
        },
    },
    "communities": {
        "name": "Relevant professional communities",
        "purpose": "Learn from and earn attention in communities where the target customer already discusses the problem.",
        "steps": [
            "Identify communities whose rules and audience match the target customer.",
            "Read participation and promotion rules before posting; record what is permitted.",
            "Contribute a useful answer, checklist, example, or open resource without disguising promotion.",
            "Only present the offer where promotion is permitted, and record qualified conversations separately from general reactions.",
        ],
        "assets": ["Useful educational post", "Problem checklist or sample", "Transparent product explanation"],
        "metrics": ["Relevant conversations", "Qualified referrals", "Offer-page visits from community sources"],
        "guardrail": "No unsolicited bulk posting, fabricated endorsements, disguised advertising, or rule evasion.",
        "fit": {
            "saas": "Useful when practitioners discuss workflows, tooling gaps, or integration problems.",
            "digital_product": "Useful when a community shares the relevant work or learning problem.",
            "productized_service": "Useful when buyers discuss recurring work they need completed.",
            "professional_service": "Useful when trust and demonstrated expertise matter.",
        },
    },
    "marketplaces": {
        "name": "Marketplaces and directories",
        "purpose": "Meet demand where buyers compare solutions, services, or digital products.",
        "steps": [
            "Shortlist marketplaces that actually accept this business model and target customer.",
            "Compare listing rules, fees, competition, payout timing, refund rules, and eligibility before selecting a platform.",
            "Prepare a platform-neutral listing and adapt it to each platform's current rules.",
            "Track qualified listing views, conversion, fees, refunds, and net contribution separately.",
        ],
        "assets": ["Marketplace title and description", "Feature and scope list", "Pricing and fee worksheet", "Demo or sample"],
        "metrics": ["Qualified listing views", "Listing-to-enquiry or purchase conversion", "Net contribution after fees and refunds"],
        "guardrail": "Platform fit, eligibility, fees, and payout terms are unverified until current official terms are checked.",
        "fit": {
            "saas": "Software directories and relevant app ecosystems may help discovery.",
            "digital_product": "Digital-product catalogues can provide buyer intent but may charge fees.",
            "productized_service": "Service marketplaces can supply demand but may impose commissions and response rules.",
            "ecommerce": "Product marketplaces may provide existing shopper demand and fulfilment requirements.",
            "marketplace": "Use only where the platform accepts the supply/demand role and model.",
            "licensing": "Specialist asset or content catalogues may fit the licensed work.",
        },
    },
    "partnerships": {
        "name": "Partnerships and affiliates",
        "purpose": "Reach adjacent audiences through partners with a credible reason to recommend or bundle the offer.",
        "steps": [
            "Map complementary products, service providers, educators, agencies, and trusted audience owners.",
            "Check audience overlap, conflict of interest, reputation, and the economics of any referral or commission.",
            "Prepare a short partner brief with the offer, ideal buyer, evidence status, referral attribution, and proposed next step.",
            "Model commission or revenue share before proposing terms; track partner-sourced qualified conversions.",
        ],
        "assets": ["Partner brief", "Referral tracking specification", "Commission and margin worksheet", "Co-marketing outline"],
        "metrics": ["Qualified partner conversations", "Active referral partners", "Partner-sourced conversion and net contribution"],
        "guardrail": "No commission, exclusivity, endorsement, or revenue-share commitment exists until terms are separately agreed.",
        "fit": {
            "saas": "Adjacent software vendors and consultants may share integration or workflow audiences.",
            "digital_product": "Creators, educators, and complementary product owners may reach the same audience.",
            "productized_service": "Agencies and consultants may refer overflow or specialist work.",
            "ecommerce": "Complementary brands and creators may support product discovery.",
            "licensing": "Publishers, agencies, or distributors may have licensing needs.",
        },
    },
    "referrals": {
        "name": "Customer and professional referrals",
        "purpose": "Create a repeatable referral path after the product or service has delivered real value.",
        "steps": [
            "Define the customer outcome that would justify asking for a referral.",
            "Create a simple, transparent referral explanation and tracking method.",
            "Ask only customers or partners with a real relationship and an appropriate reason to refer.",
            "Record referral source, qualification, conversion, incentive cost, and any required disclosure.",
        ],
        "assets": ["Referral explanation", "Tracking fields", "Optional referral incentive economics"],
        "metrics": ["Qualified referrals", "Referral-to-customer conversion", "Incentive cost per acquired customer"],
        "guardrail": "Do not imply a customer exists or fabricate testimonials; use only real, permissioned feedback.",
        "fit": {
            "saas": "Can fit products with demonstrable recurring value and identifiable user teams.",
            "digital_product": "Can fit products with shareable outputs or professional peer networks.",
            "productized_service": "Can fit after successful delivery and explicit client permission.",
            "professional_service": "Can fit trust-based services after genuine client outcomes.",
        },
    },
    "direct_sales": {
        "name": "Targeted direct sales",
        "purpose": "Test the offer with a small, well-qualified set of organisations or buyers.",
        "steps": [
            "Define objective account-fit criteria and lawful ways to identify relevant organisations.",
            "Build a small qualified account list using permitted public or supplied sources; avoid personal data that is not needed.",
            "Prepare a tailored value hypothesis and a concise first-touch draft for each buyer type.",
            "Record responses, disqualification reasons, sales-cycle time, delivery capacity, and economics.",
        ],
        "assets": ["Ideal-customer profile", "Account qualification checklist", "Personalised first-touch draft", "Discovery-call outline"],
        "metrics": ["Qualified accounts", "Positive reply or meeting rate", "Qualified opportunity rate", "Time to decision"],
        "guardrail": "No automated scraping of personal contact details, mass unsolicited messaging, or claim of buyer interest without evidence.",
        "fit": {
            "saas": "Useful for a defined B2B buyer with costly, specific workflow problems.",
            "productized_service": "Useful when the buyer and scope can be identified before delivery.",
            "professional_service": "Useful for high-trust or higher-consideration services.",
            "licensing": "Useful for named organisations with a clear rights or distribution need.",
        },
    },
    "paid_acquisition": {
        "name": "Paid acquisition",
        "purpose": "Test whether paid reach can acquire qualified demand at sustainable economics.",
        "steps": [
            "Verify audience availability, current platform policy, targeting options, attribution, and competitive context.",
            "Model contribution margin, target acquisition cost, conversion assumptions, and a stop-loss before any campaign.",
            "Prepare one message and one landing-page variant with end-to-end conversion tracking.",
            "Compare observed acquisition cost and customer quality with the economic ceiling; stop or revise when the ceiling is exceeded.",
        ],
        "assets": ["Ad concept and copy", "Landing-page variant", "Tracking plan", "Acquisition-cost and stop-loss worksheet"],
        "metrics": ["Qualified click-through rate", "Cost per qualified lead", "Customer acquisition cost", "Contribution after acquisition cost"],
        "guardrail": "No advertising spend or campaign launch is performed by this planning tool. A supplied budget ceiling is planning input, not permission to spend.",
        "fit": {
            "saas": "Potential fit when recurring contribution margin and conversion tracking are understood.",
            "digital_product": "Potential fit when price, refunds, platform fees, and conversion economics are known.",
            "ecommerce": "Potential fit when gross margin, fulfilment, returns, and shipping are measured.",
            "productized_service": "Potential fit only when capacity and delivery margin support acquisition cost.",
        },
    },
    "integrations": {
        "name": "Integration ecosystems",
        "purpose": "Reach users through software, platforms, or workflows that complement the product.",
        "steps": [
            "Identify platforms already used by the target customer and verify their current developer or listing requirements.",
            "Choose one integration that removes a real adoption barrier or creates a useful workflow.",
            "Prepare a working integration, documentation, support boundary, and compatibility checklist.",
            "Measure connected activations and retained usage rather than counting directory impressions alone.",
        ],
        "assets": ["Integration brief", "Technical compatibility matrix", "Setup guide", "Support and maintenance scope"],
        "metrics": ["Qualified integration discovery", "Successful connected activations", "Retained usage from integration channel"],
        "guardrail": "No API listing, platform approval, compatibility, or partner relationship is assumed before verification.",
        "fit": {
            "saas": "Strong conceptual fit when the offer improves an existing software workflow.",
            "marketplace": "Can improve supply or demand access when platform APIs and terms permit.",
            "professional_service": "Can improve workflow delivery or client onboarding.",
        },
    },
    "launch_platforms": {
        "name": "Launch platforms and curated directories",
        "purpose": "Create a focused launch moment with a clear audience, useful demonstration, and feedback path.",
        "steps": [
            "Shortlist launch communities and directories whose audience and launch rules fit the offer.",
            "Review current admission criteria, posting cadence, disclosure rules, and launch timing.",
            "Prepare a concise story, demo, screenshots, and an explicit feedback question.",
            "Measure qualified follow-up conversations and activation, not launch-day attention alone.",
        ],
        "assets": ["Launch description", "Product demo", "Screenshots or sample", "Feedback and attribution form"],
        "metrics": ["Qualified launch visitors", "Demo completion", "Activated users or qualified enquiries"],
        "guardrail": "Do not imply platform acceptance, endorsements, launch dates, or audience size before confirmation.",
        "fit": {
            "saas": "May fit when the product is self-serve and demonstrable.",
            "digital_product": "May fit when a sample provides quick proof of utility.",
            "ecommerce": "May fit curated products with clear differentiation.",
            "marketplace": "May fit when both sides of the marketplace can be explained clearly.",
        },
    },
}


def _clean_text(value: Any, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text.")
    cleaned = " ".join(value.split())
    if len(cleaned) < minimum or len(cleaned) > maximum:
        raise ValueError(f"{field} must contain between {minimum} and {maximum} characters.")
    if any(ord(char) < 32 for char in cleaned):
        raise ValueError(f"{field} cannot contain control characters.")
    return cleaned


def go_to_market_plan_matches_task(task: str) -> bool:
    """Match an explicit request for go-to-market, acquisition, or sales-preparation work."""
    normalized = " ".join(str(task or "").lower().split())
    if not normalized:
        return False
    if re.search(
        r"\b(?:don't|do not|never|avoid|without)\b.{0,100}\b(?:market|marketing|promot|acquisition|go.to.market|sales funnel|launch plan)\b",
        normalized,
    ):
        return False
    action = re.search(
        r"\b(?:create|build|prepare|develop|design|generate|draft|plan|make|produce)\b",
        normalized,
    )
    subject = re.search(
        r"\b(?:go.to.market|gtm|customer acquisition|channel strategy|marketing plan|"
        r"sales funnel|launch plan|growth plan|promotional assets|sales enablement)\b",
        normalized,
    )
    return bool(action and subject)


def build_product_go_to_market_pack(
    product: Any,
    *,
    business_model: str,
    target_customer: str,
    problem: str,
    offer: str,
    differentiator: str,
    pricing_model: str,
    price_and_terms: str,
    channels: list[str],
    constraints: list[str] | None = None,
    launch_window_days: int = 14,
    spend_ceiling: str | None = None,
    validation_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a deterministic multi-channel planning pack and its private files."""
    model = str(business_model or "").strip().lower()
    if model not in BUSINESS_MODELS:
        raise ValueError(f"business_model must be one of: {', '.join(sorted(BUSINESS_MODELS))}.")
    price_type = str(pricing_model or "").strip().lower()
    if price_type not in PRICING_MODELS:
        raise ValueError(f"pricing_model must be one of: {', '.join(sorted(PRICING_MODELS))}.")
    if not isinstance(channels, list) or not 3 <= len(channels) <= 8:
        raise ValueError("Select between 3 and 8 distinct acquisition channels.")
    normalized_channels = [str(channel or "").strip().lower() for channel in channels]
    if len(set(normalized_channels)) != len(normalized_channels):
        raise ValueError("Acquisition channels must be unique.")
    unknown = [channel for channel in normalized_channels if channel not in CHANNELS]
    if unknown:
        raise ValueError(f"Unsupported acquisition channels: {', '.join(unknown)}.")
    if not isinstance(launch_window_days, int) or not 7 <= launch_window_days <= 90:
        raise ValueError("launch_window_days must be between 7 and 90.")
    if constraints is None:
        constraints = []
    if not isinstance(constraints, list) or len(constraints) > 12:
        raise ValueError("constraints must contain at most 12 text entries.")
    clean_constraints = [_clean_text(item, "Constraint", 2, 300) for item in constraints]
    clean_budget = None
    if spend_ceiling is not None:
        clean_budget = _clean_text(spend_ceiling, "spend_ceiling", 2, 100)

    inputs = {
        "business_model": model,
        "target_customer": _clean_text(target_customer, "target_customer", 8, 500),
        "problem": _clean_text(problem, "problem", 8, 700),
        "offer": _clean_text(offer, "offer", 8, 700),
        "differentiator": _clean_text(differentiator, "differentiator", 8, 500),
        "pricing_model": price_type,
        "price_and_terms": _clean_text(price_and_terms, "price_and_terms", 2, 300),
        "channels": normalized_channels,
        "constraints": clean_constraints,
        "launch_window_days": launch_window_days,
        "spend_ceiling": clean_budget,
    }
    raw_evidence = validation_summary if isinstance(validation_summary, dict) else {}
    evidence = {
        "record_count": int((raw_evidence.get("summary") or {}).get("record_count", 0) or 0),
        "outcome_record_counts": dict((raw_evidence.get("summary") or {}).get("outcome_record_counts") or {}),
        "event_type_record_counts": dict((raw_evidence.get("summary") or {}).get("event_type_record_counts") or {}),
        "independently_verified": False,
    }
    canonical = {
        "product_id": str(getattr(product, "id", "")),
        "product_name": str(getattr(product, "name", "")),
        "inputs": inputs,
        "validation_evidence_snapshot": evidence,
    }
    plan_id = hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]
    product_name = str(getattr(product, "name", "Product")).strip() or "Product"

    experiments: list[dict[str, Any]] = []
    for channel_id in normalized_channels:
        template = CHANNELS[channel_id]
        fit = template.get("fit", {}).get(model)
        if fit is None:
            fit = (
                "Use only if a small test can reach the defined buyer and produce a measurable, "
                "qualified conversion without changing the underlying offer."
            )
        experiments.append({
            "channel_id": channel_id,
            "channel": template["name"],
            "purpose": template["purpose"],
            "fit_hypothesis": fit,
            "experiment_steps": list(template["steps"]),
            "required_assets": list(template["assets"]),
            "primary_metrics": list(template["metrics"]),
            "guardrail": template["guardrail"],
            "planned_window_days": launch_window_days,
            "status": "prepared_not_launched",
            "actual_results": None,
            "decision_threshold": "Set a numeric threshold from the product's real unit economics and baseline before launch; none has been invented here.",
            "research_status": "Current platform, audience, fees, policies and competition still need source verification.",
        })

    budget_text = (
        f"A planning ceiling of {clean_budget} was supplied. It does not authorise expenditure."
        if clean_budget
        else "No spend ceiling was supplied. Budget availability and paid-channel affordability remain unknown."
    )
    evidence_text = (
        f"{evidence['record_count']} owner-attested observation(s) are on file. "
        "Outcome counts describe records, not unique people or independently verified demand."
        if evidence["record_count"]
        else "No product-validation observations are recorded. Do not describe buyer demand as validated."
    )
    plan = {
        "schema_version": "1.0",
        "plan_id": plan_id,
        "product_id": canonical["product_id"],
        "product_name": product_name,
        "business_model": model,
        "positioning": {
            "target_customer": inputs["target_customer"],
            "problem": inputs["problem"],
            "offer": inputs["offer"],
            "differentiator": inputs["differentiator"],
            "pricing_model": price_type,
            "price_and_terms": inputs["price_and_terms"],
        },
        "channels": experiments,
        "constraints": clean_constraints,
        "launch_window_days": launch_window_days,
        "spend_treatment": budget_text,
        "validation_evidence": evidence,
        "execution_status": "prepared_not_launched",
        "external_actions_performed": False,
        "market_demand_verified": False,
        "sales_verified": False,
        "revenue_verified": False,
    }

    plan_markdown = [
        f"# Go-to-market plan: {product_name}",
        "",
        f"- Plan ID: `{plan_id}`",
        f"- Business model: `{model}`",
        f"- Planning horizon: {launch_window_days} days",
        "- Status: Prepared internally; not launched",
        "",
        "## Positioning",
        f"- Target customer: {inputs['target_customer']}",
        f"- Problem: {inputs['problem']}",
        f"- Offer: {inputs['offer']}",
        f"- Differentiator: {inputs['differentiator']}",
        f"- Pricing model: {price_type}",
        f"- Price and terms: {inputs['price_and_terms']}",
        "",
        "## Channel portfolio",
    ]
    for index, experiment in enumerate(experiments, start=1):
        plan_markdown.extend([
            f"{index}. **{experiment['channel']}**",
            f"   - Hypothesis: {experiment['fit_hypothesis']}",
            f"   - Purpose: {experiment['purpose']}",
            f"   - Primary measures: {', '.join(experiment['primary_metrics'])}",
        ])
    plan_markdown.extend([
        "",
        "## Spend and validation status",
        budget_text,
        evidence_text,
        "",
        "## Constraints and assumptions",
        *([f"- {item}" for item in clean_constraints] or ["- No additional constraints were supplied."]),
        "",
        "This plan is a prepared experiment portfolio, not evidence of customer demand, platform approval, sales, or revenue.",
        "Verify platform terms, audience fit, claims, unit economics, attribution, and delivery capacity before launch.",
    ])

    landing_page = f"""# {product_name}

## {inputs['offer']}

For {inputs['target_customer]}.

### The problem
{inputs['problem']}

### The offer
{inputs['offer']}

### Why consider this approach
{inputs['differentiator']}

### Pricing
{inputs['price_and_terms']}

### Before this page goes live
- Confirm that every product capability and outcome described here is currently real.
- Add a working demonstration or sample when available.
- Define the conversion action and analytics events.
- Add verified terms, privacy information, support boundaries, and refund/cancellation details where applicable.
- Replace no claims with testimonials, customer counts, or performance numbers unless real evidence and permission exist.

**Status:** Draft copy only. This page has not been published and does not establish demand.
"""

    marketplace_listing = f"""# Marketplace / directory listing draft

**Product:** {product_name}

**Category hypothesis:** {model.replace('_', ' ')}

**Short description:** {inputs['offer']}

**Intended buyer:** {inputs['target_customer']}

**Problem addressed:** {inputs['problem']}

**Differentiation:** {inputs['differentiator']}

**Pricing model:** {price_type}

**Price and terms:** {inputs['price_and_terms']}

## Platform review checklist
- Verify that the platform accepts this business model and product category.
- Verify current listing requirements, fees, payout timing, refund rules, prohibited claims, and eligibility.
- Prepare product screenshots, a real demo, support details, and a truthful feature list.
- Record the source and date of any platform fee, conversion, or audience estimate before using it in a decision.

**Status:** Platform-neutral draft; no listing has been submitted or published.
"""

    partner_brief = f"""# Partner brief: {product_name}

## Collaboration hypothesis
A partner serving **{inputs['target_customer']}** may encounter the problem: {inputs['problem']}

## Offer
{inputs['offer']}

## Differentiator
{inputs['differentiator']}

## Commercial model
{price_type}: {inputs['price_and_terms']}

## Potential partner types
- Complementary software or service providers
- Consultants, agencies, or educators who serve the same buyer
- Communities, publishers, or distributors with a relevant audience

## Qualification questions
1. Is the audience genuinely shared and relevant?
2. Does the partner have permission and a credible reason to recommend this offer?
3. What evidence supports the product's claims?
4. What referral attribution and economics would be fair after fees and delivery costs?
5. What support, liability, data-sharing, and conflict boundaries apply?

No commission, endorsement, exclusivity, or partnership is currently agreed. This is an internal preparation document only.
"""

    direct_sales = f"""# Targeted sales preparation: {product_name}

## Qualified buyer profile
{inputs['target_customer']}

## Problem and value hypothesis
{inputs['problem']}

## Offer
{inputs['offer']}

## Differentiator
{inputs['differentiator']}

## First-touch draft
Hello,

I am researching how teams in your area handle the following problem: {inputs['problem']}

We are developing an offer intended to help with this: {inputs['offer']}

Would a short discussion or review of a sample be relevant to your current process?

This is a draft for a human-reviewed, individually relevant interaction. Check the recipient, lawful basis, platform rules, and relevance before any use. No message has been sent.
"""

    csv_buffer = io.StringIO()
    writer = csv.writer(csv_buffer, lineterminator="\n")
    writer.writerow([
        "channel", "hypothesis", "source_or_campaign", "impressions", "qualified_visits",
        "qualified_leads", "conversions", "cash_received", "direct_cost", "delivery_hours",
        "refunds_or_reversals", "status", "learning", "next_decision",
    ])
    for experiment in experiments:
        writer.writerow([
            experiment["channel_id"],
            experiment["fit_hypothesis"],
            "", "", "", "", "", "", "", "", "",
            "prepared_not_launched", "", "",
        ])

    files = {
        f"go-to-market/plans/{plan_id}/plan.md": "\n".join(plan_markdown) + "\n",
        f"go-to-market/plans/{plan_id}/channel-experiments.json": json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
        f"go-to-market/plans/{plan_id}/landing-page-copy.md": landing_page,
        f"go-to-market/plans/{plan_id}/marketplace-listing-draft.md": marketplace_listing,
        f"go-to-market/plans/{plan_id}/partner-brief.md": partner_brief,
        f"go-to-market/plans/{plan_id}/direct-sales-preparation.md": direct_sales,
        f"go-to-market/plans/{plan_id}/measurement-template.csv": csv_buffer.getvalue(),
    }
    return {
        "plan": plan,
        "plan_id": plan_id,
        "files": files,
        "file_paths": sorted(files),
        "validation_note": evidence_text,
    }

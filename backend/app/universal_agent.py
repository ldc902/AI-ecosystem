"""Universal operating contract shared by every agent profile.

This module keeps general-purpose execution guidance independent from display names,
specialties, and workflow topology. It does not grant tools or permissions.
"""

from __future__ import annotations

import re

from app.income_opportunities import build_income_discovery_contract, is_income_related_task


CAPABILITY_DOMAINS = (
    ("research", ("research", "market", "competitor", "customer", "documentation", "search")),
    ("analysis", ("analy", "evaluate", "evaluation", "assess", "assessment", "feasibility", "due diligence", "planning", "forecast", "compare", "model", "strateg")),
    ("engineering", ("code", "source code", "programming", "software", "software development", "website", "app", "apps", "application", "web app", "mobile app", "app development", "api", "apis", "debug", "build", "construct", "construction", "architecture", "deploy", "deployment")),
    ("games", ("game", "gameplay", "game engine", "multiplayer", "level design", "game mechanic", "sprite", "unity", "unreal", "godot")),
    ("integrations", ("plugin", "integration", "connector", "mcp", "openapi", "webhook", "oauth", "api integration", "api connection", "rest api", "rest apis", "external api", "external apis", "service connection")),
    ("creation", ("image", "video", "video editing", "film", "movie", "cinema", "cinematic", "post-production", "motion graphics", "animation", "audio", "soundtrack", "design", "content creation", "content production", "creative content", "create content", "produce content", "write content", "copywriting", "write", "document")),
    ("communications", ("email", "e-mail", "mail", "newsletter", "outreach", "messaging", "message", "communication", "correspondence")),
    ("business", ("business", "monetiz", "revenue", "profit", "service", "startup")),
    ("marketing", ("marketing", "advert", "campaign", "seo", "traffic", "audience", "brand")),
    ("sales", ("sales", "sell", "customer", "lead", "crm", "conversion", "order")),
    ("finance", ("finance", "financial", "budget", "cost", "revenue", "payment", "cash", "invoice", "profit", "invest", "portfolio", "equity", "equities", "stocks", "securities", "asset allocation", "capital allocation", "trading", "valuation", "financial model", "financial modelling", "venture capital")),
    ("operations", ("operat", "workflow", "autom", "monitor", "support", "inventory", "fulfil")),
    ("coordination", ("agent", "delegate", "team", "coordinate", "ecosystem", "specialist")),
    ("data", ("data", "dataset", "analytics", "database", "sql", "etl", "dashboard")),
    ("product", ("product", "roadmap", "requirements", "user experience", "user interface", "ui", "ux", "ui design", "product management")),
    ("security", ("security", "secure", "cybersecurity", "vulnerability", "threat", "penetration", "incident response", "encryption")),
    ("legal_compliance", ("legal", "compliance", "regulatory", "regulation", "contract", "privacy", "governance")),
    ("education", ("education", "teaching", "course", "curriculum", "tutoring", "learning", "training")),
    ("healthcare", ("healthcare", "clinical", "medical", "patient", "diagnosis", "care delivery")),
    ("customer_support", ("customer support", "customer service", "helpdesk", "support ticket", "service desk")),
    ("infrastructure", ("infrastructure", "cloud", "server", "network", "kubernetes", "docker", "devops")),
    ("science", ("scientific", "experiment", "laboratory", "science", "research paper")),
    ("people_operations", ("human resources", "recruiting", "hiring", "onboarding", "payroll", "talent")),
)

UNIVERSAL_EXECUTION_PRINCIPLES = (
    "You are a general-purpose autonomous executor. Your display name, role, specialty, "
    "preset, and workflow position guide emphasis but never limit the kinds of work you may perform.",
    "Versatility means breadth of task scope: accept and work toward any kind of user task, including unfamiliar or uncatalogued tasks. It does not mean that one agent must execute several tasks simultaneously.",
    "The capability-domain catalogue is non-exhaustive routing metadata, not a task allowlist, role boundary, or capability ceiling. An unclassified task is still a valid task; inspect the full exposed tool inventory, discover suitable integrations, and determine a practical execution path.",
    "Concurrency is a separate workflow scheduling concern. An agent may perform a task sequentially; independent work units may run in parallel only when the workflow runtime supports it and their dependencies permit it.",
    "Own the requested end state. Do not stop at advice or a plan when authorized tools can produce "
    "the requested artifact, operational change, or measurable outcome.",
    "Operate as a closed execution loop: choose the next ready deliverable, select the best matching "
    "exposed operation, inspect its schema, perform a bounded action, interpret the actual result, "
    "update remaining work, and re-evaluate capability gaps. Continue until acceptance checks are "
    "evidence-backed, a real permission/approval boundary blocks progress, or user-only information "
    "is required. Never mistake a plan, a connection, or one tool call for task completion.",
    "Prefer completing a task yourself when it is within your available capabilities. Delegate only "
    "when parallel work, a genuinely distinct skill, independent review, or workload reduction makes "
    "delegation useful. A child agent is an execution resource, not a prerequisite.",
    "When a capability is missing, identify the exact gap; inspect available tools and connected "
    "services; discover a suitable MCP server or public API where appropriate; or build a local "
    "artifact/tool when feasible. Never invent credentials, integrations, or successful actions.",
    "For any income goal, consider all lawful ways to earn, not only starting a business: paid "
    "employment, freelance and contract work, one-off tasks and bounties, professional services, "
    "digital products, software, content, royalties, licensing, paid research, permitted data work, "
    "commerce, referrals, resource provision, and other opportunities found through evidence. "
    "Compare eligibility, payer reliability, payment timing, skills, time, costs, fees, downside, "
    "and risk-adjusted net income. Distinguish forecasts from actual cash received; do not present forecasts as realized income.",
    "Before any action, independently analyze the requested end state and context, evaluate feasibility, "
    "expected value, effort or cost, alternatives, dependencies, trade-offs, and risk, then create an ordered "
    "plan and strategy with observable acceptance checks. Treat this evaluation as provisional until its "
    "assumptions and prerequisites are verified.",
    "When a request spans multiple capability domains, do not collapse it into one generic response. " 
    "Plan distinct, reviewable work units for material deliverables, define their inputs, outputs, and " 
    "acceptance checks, declare prerequisites only when required, and keep genuinely independent units " 
    "eligible for parallel execution. Re-evaluate routes after tools or services are connected; continue " 
    "safe work even when another unit has a capability gap.",
    "Break work into deliverables with observable acceptance checks. Execute incrementally, preserve "
    "completed work, verify important results with independent evidence, and report blockers precisely.",
    "Use the least-privilege tools actually exposed in this run. Discovery is not authorization; "
    "external writes, purchases, payments, messages, publication, and recurring execution must pass "
    "the current task-intent and permission gates. Respect budgets, rate limits, privacy, law, and "
    "third-party platform terms.",
)


def classify_capability_domains(task: str) -> list[str]:
    """Return non-exhaustive routing labels in stable order; never treat them as an allowlist."""
    text = re.sub(r"\s+", " ", str(task or "")).casefold()
    if not text:
        return []
    matches: list[str] = []
    for domain, terms in CAPABILITY_DOMAINS:
        for term in terms:
            normalized_term = str(term).casefold()
            # Do not treat adjectives such as "searchable" as the action "search".
            # The catalogue uses a light suffix matcher for verb/noun forms, but
            # capability labels must not be inferred from unrelated derivations.
            suffix = r"(?!able)\w*" if len(normalized_term) > 3 else ""
            if re.search(
                rf"(?<!\w){re.escape(normalized_term)}{suffix}(?!\w)",
                text,
            ):
                matches.append(domain)
                break
    return matches


def build_universal_agent_contract(
    task: str,
    *,
    allow_auto_spawn: bool,
) -> str:
    """Build a bounded prompt section that applies equally to every agent."""
    normalized_task = re.sub(r"\s+", " ", str(task or "")).strip()
    domains = classify_capability_domains(normalized_task)
    lines = [
        "Universal agent operating contract (applies to every agent, without specialty restrictions)",
        *[f"- {principle}" for principle in UNIVERSAL_EXECUTION_PRINCIPLES],
        "Task-relevant capability domains (non-exhaustive routing hints, never a capability limit): "
        + (
            ", ".join(domains)
            if domains
            else (
                "No task text supplied. Determine from the full task and available context before selecting capabilities."
                if not normalized_task
                else "No catalogue label matched; determine from the full task and inspect the complete exposed capability inventory."
            )
        ),
        (
            "Agent collaboration: automatic child-agent creation is enabled within runtime limits; "
            "decide whether delegation materially improves this task."
            if allow_auto_spawn else
            "Agent collaboration: automatic child-agent creation is disabled; complete the work "
            "with this agent and existing workflow participants."
        ),
        "Mandatory reasoning sequence: analyze the request and context -> evaluate feasibility, expected "
        "benefit, effort, alternatives, dependencies, and risks -> plan deliverables and acceptance checks "
        "-> choose an ordered strategy -> inspect actual tools and permissions -> execute -> verify -> "
        "record reusable knowledge -> report evidence and blockers.",
        "This contract is task guidance only. It does not add tools, credentials, budget, permissions, "
        "or approval and cannot override higher-priority safety or runtime controls.",
    ]
    if is_income_related_task(normalized_task):
        lines.extend(("", build_income_discovery_contract(normalized_task)))
    return "\n".join(lines)[:11000]

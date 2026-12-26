"""Universal operating contract shared by every agent profile.

This module keeps general-purpose execution guidance independent from display names,
specialties, and workflow topology. It does not grant tools or permissions.
"""

from __future__ import annotations

import re


CAPABILITY_DOMAINS = (
    ("research", ("research", "market", "competitor", "customer", "documentation", "search")),
    ("computer_use", ("computer use", "browser automation", "browser interaction", "web interface", "screen navigation", "user interface automation", "click links", "fill fields")),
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
    "When verification finds specific, evidence-grounded gaps in a text-only response and no tool or external action was attempted, make one bounded repair attempt and verify the revised response again. Never use text repair to simulate a missing tool result, external state change, permission, credential, file, or source.",
    "A failed tool call is feedback, not automatic completion or an automatic stop. Diagnose the actual result, correct recoverable inputs, inspect state before any uncertain write retry, choose an authorized alternative capability when appropriate, preserve independent progress, and verify the requested outcome. Never bypass permission or approval boundaries or repeat an ambiguous external write.",
    "Use the least-privilege tools actually exposed in this run. Discovery is not authorization; "
    "external writes, purchases, payments, messages, publication, and recurring execution must pass "
    "the current task-intent and permission gates. Respect budgets, rate limits, privacy, law, and "
    "third-party platform terms.",
)

_PRODUCT_BUILD_INTENT = re.compile(
    r"\b(?:build|create|develop|implement|construct|produce|prototype|ship|deliver|make|code)\b",
    re.IGNORECASE,
)
_PRODUCT_CODE_WRITING_INTENT = re.compile(
    r"\bwrite\s+(?:(?:the|a|an)\s+)?(?:source\s+)?"
    r"(?:code|software|program|application|app|tool|plugin|website|web\s+app|"
    r"mobile\s+app|game|api)\b|"
    r"\bwrite\s+(?:a\s+)?(?:python|javascript|typescript|java|c\+\+|c#|go|rust|"
    r"bash|shell)\s+script\b",
    re.IGNORECASE,
)
_PRODUCT_DESIGN_INTENT = re.compile(
    r"\bdesign\s+(?:(?:a|an|the|this|that)\s+)?"
    r"(?:product|service|software|website|web\s+app|mobile\s+app|application|app|"
    r"game|tool|platform|plugin|api|system|architecture|database|workflow|"
    r"integration|user\s+interface|ui)\b",
    re.IGNORECASE,
)
_PRODUCT_BUILD_ARTIFACT = re.compile(
    r"\b(?:products?|services?|software|code|source\s+code|tools?|agents?|websites?|web apps?|"
    r"mobile apps?|applications?|apis?|saas|dashboards?|games?|plugins?|platforms?|"
    r"digital tools?|storefronts?|e-commerce|client portals?|microservices?|browser extensions?|"
    r"extensions?|modules?|components?|courses?|training programs?|workflows?|integrations?)\b",
    re.IGNORECASE,
)
_EXTERNAL_CONNECTION_INTENT = re.compile(
    r"\b(?:connect|integrate|link|attach|configure|set up|install)\b",
    re.IGNORECASE,
)
_EXTERNAL_CONNECTION_TARGET = re.compile(
    r"\b(?:api|apis|mcp|openapi|plugin|connector|integration|external service|"
    r"third.party service|platform|database|crm|cloud service|payment provider|"
    r"developer tool|connected tool|github|service account)\b",
    re.IGNORECASE,
)


def is_product_or_service_build_task(task: str) -> bool:
    """Identify explicit requests to create or materially develop a deliverable."""
    normalized = re.sub(r"\s+", " ", str(task or "")).strip()
    has_build_intent = bool(
        _PRODUCT_BUILD_INTENT.search(normalized)
        or _PRODUCT_CODE_WRITING_INTENT.search(normalized)
        or _PRODUCT_DESIGN_INTENT.search(normalized)
    )
    if not normalized or not has_build_intent:
        return False
    if not _PRODUCT_BUILD_ARTIFACT.search(normalized):
        return False
    # Explanations and feasibility questions are not themselves build requests.
    if re.match(
        r"^(?:what\b|why\b|how(?:\s+(?:to|do|does|can|could|would|should))?\b|"
        r"explain\b|describe\b|tell\s+me\b)",
        normalized,
        re.IGNORECASE,
    ):
        return False
    if re.search(
        r"\b(?:whether to|whether we should|should we|evaluate whether|research whether)\b",
        normalized,
        re.IGNORECASE,
    ):
        return False
    return True


MEDIA_PRODUCTION_PRINCIPLES = (
    "Media production: classify the requested output precisely as a still image, animated image/GIF, short MP4 clip, edited video, or long-form film. These are different deliverables; never substitute one format or production stage for another.",
    "For narrative films and multi-scene videos, create a coherent treatment and script, define scenes and shots, plan visual continuity and sound, then generate or source the required scene assets. Keep character, setting, wardrobe, lighting, framing, and style consistent across shots.",
    "When one saved MP4 needs trimming or timed subtitles, use list_workspace_assets to retrieve its exact asset ID and call assemble_workspace_film with one scene; the isolated editor preserves the source audio unless a replacement soundtrack is supplied. When two or more scene clips are saved, keep their intended order and use the same tool to assemble the final MP4 with hard cuts. If the source scene sound matters, set preserve_source_audio=true to trim and concatenate each scene's original audio in timeline order; clips with no audio contribute silence. A supplied soundtrack can mix underneath the original scene audio at a lower level when preserve_source_audio=true, or replace it by default when that flag is false. Timed subtitle cue text must be supplied or produced by an enabled transcription capability; the editor does not automatically transcribe speech.",
    "Use the image generator for still artwork. For an existing saved PNG, JPEG, or WebP, locate its exact asset ID with list_workspace_assets and use edit_workspace_image; it saves a new derivative and never overwrites the source. The image edit is a billable OpenAI API operation and requires an eligible configured provider. Use the animation generator for GIF loops and the video generator for MP4 clips. A single generated clip is not a completed long-form film. Discover and connect a suitable editing/assembly capability when a final multi-scene film is requested; assemble and render the final timeline when an executable tool is available.",
    "Video generation and video editing are separate capabilities. Do not claim to have trimmed, composited, subtitled, mixed, color-graded, or transformed user-supplied footage unless an actual editing operation and output confirm it.",
    "Include narration, dialogue, captions, sound design, and music when requested and supported. Use original or properly licensed material; do not invent rights or claim that a soundtrack was mixed when no such operation occurred.",
    "Verify that each requested asset was saved, that the final media file exists, and that its actual format, duration, and dimensions match the requested deliverable where those properties can be inspected. Report missing editing, assembly, or rendering capabilities as precise blockers while preserving completed scenes and production materials.",
)


def is_media_production_task(task: str) -> bool:
    """Identify a request to create, edit, or assemble visual/audio media."""
    normalized = re.sub(r"\s+", " ", str(task or "")).strip()
    if not normalized:
        return False
    has_media = bool(re.search(
        r"\b(?:images?|pictures?|photos?|illustrations?|logos?|visuals?|graphics?|"
        r"animations?|gifs?|videos?|movies?|films?|clips?|trailers?|documentaries?|"
        r"reels?|shorts?|audio|soundtracks?|voiceovers?|motion\s+graphics?)\b",
        normalized,
        re.IGNORECASE,
    ))
    has_production_intent = bool(re.search(
        r"\b(?:create|make|produce|generate|render|draw|design|edit|assemble|cut|"
        r"animate|film|shoot|record|compose|develop|build|deliver|export|add|remove|"
        r"convert|transform|enhance|upscale|subtitle|caption|mix)\b",
        normalized,
        re.IGNORECASE,
    ))
    return has_media and has_production_intent


def is_external_connection_task(task: str) -> bool:
    """Identify explicit requests to connect or integrate an external capability."""
    normalized = re.sub(r"\s+", " ", str(task or "")).strip()
    return bool(
        normalized
        and _EXTERNAL_CONNECTION_INTENT.search(normalized)
        and _EXTERNAL_CONNECTION_TARGET.search(normalized)
    )


PRODUCT_SERVICE_DELIVERY_PRINCIPLES = (
    "Product/service delivery: build the requested thing, not just a proposal, roadmap, validation bundle, screenshot, or marketing pack. First define the intended user, problem, core outcome, smallest useful scope, and observable acceptance checks.",
    "Create a complete working vertical slice. Implement the actual user-facing flow and underlying behavior, including data handling, input validation, useful error/empty states, and persistence when the product requires it. Do not substitute placeholder buttons, TODOs, pseudocode, static mock screens, or invented demo results for requested functionality.",
    "Choose the stack and implementation approach from the runtimes, packages, tools, and services that are actually available. Inspect the existing project before replacing files. Do not assume network package installation or hidden credentials; prefer a working offline-compatible implementation when external dependencies are unavailable.",
    "For software products, create a coherent project tree with source, tests for critical behavior, setup/run instructions, example configuration without secrets, and representative sample data. For APIs, include a usable contract and behavior tests. For web interfaces, cover the main user journey, responsive layout, keyboard/accessibility basics, and meaningful failure states.",
    "For non-software services, create the real service deliverables: a clearly scoped offer, customer intake, execution procedure, reusable templates, quality checklist, sample finished output, handoff instructions, and explicit service boundaries. Do not stop at a business plan.",
    "For creative, educational, research, or data products, produce the actual requested assets or content with available creation tools, plus source/editable material, usage instructions, and a quality review where supported. A prompt describing an asset is not the asset.",
    "Use relevant existing integrations to make the product genuinely useful. If a required capability is missing, discover a suitable MCP server or public API and connect it when the existing connection tool confirms it is eligible. Inspect the imported tool schema and test the connection with a safe operation before relying on it.",
    "When an integration requires owner OAuth, a secret, tenant configuration, payment authority, or another owner-only step, do not fabricate it or abandon the rest of the build. Create a clean adapter/configuration boundary, continue the locally testable product work, and identify the exact owner step that remains.",
    "Run behavior-focused checks against the final saved revision, not merely syntax checks when functionality is requested. Inspect failures, fix the product, and rerun the relevant checks after the last edit. Never claim a check covers behavior it did not execute.",
    "Package the result so another person or agent can actually use it: provide a concise README, installation and run steps, configuration reference, example inputs/outputs, test commands, known limitations, and a short demonstration path. Report the saved product and the exact verified capabilities.",
    "Keep prototype, tested local product, externally connected product, deployed service, customer-accepted delivery, and received revenue as distinct states. Prepare a release package when external deployment is not authorized; never claim it is live or commercially validated without evidence.",
)


EXTERNAL_CONNECTION_PRINCIPLES = (
    "External connection: first inspect the tools and services already available to this agent; do not confuse a workflow edge or a registry listing with an external connection.",
    "When a capability is missing, search the official MCP Registry or public OpenAPI catalogue with a precise service/capability term and useful synonyms. Use the connection operation on the exact candidate returned by discovery when its endpoint is eligible for connection without owner-only secrets or tenant setup.",
    "After connecting, inspect the actual imported operation names, schemas, authentication requirements, and per-agent grants. Confirm the connection with a safe read-only call where one exists; a saved connection or imported schema alone is not proof that the service responds.",
    "If OAuth consent, owner credentials, tenant details, or service-owner approval is required, state exactly what is missing and why. Do not generate, request, expose, or invent secrets in tool arguments; keep unrelated work moving with a local adapter or a clearly marked unconnected interface.",
    "A connection does not authorize writes. Use a mutating operation only when the current task expressly requests that action and the agent already has the corresponding operation grant and any required approval. Never infer permission to contact people, publish, spend, purchase, or move funds from a general request to build or connect a product.",
)



_EXPLANATORY_TEXT_REQUEST = re.compile(
    r"^(?:(?:what\s+(?:is|are|does|do))|why\b|how\s+(?:do|does|can|could|would|should|to)\b|"
    r"explain\b|describe\b|tell\s+me\b|give\s+me\s+(?:an\s+)?overview\b|"
    r"summari[sz]e\b|translate\b|rewrite\b|draft\b|compose\b|write\b|"
    r"calculate\b|solve\b|brainstorm\b|list\b|analy[sz]e\b|review\b|"
    r"(?:can|could|would|will)\s+you\s+(?:please\s+)?(?:explain|describe|tell\s+me|summari[sz]e|translate|rewrite|draft|compose|write|calculate|solve|brainstorm|list|analy[sz]e|review)\b)",
    re.IGNORECASE,
)
_TOOL_ACTION_REQUEST = re.compile(
    r"^(?:please\s+|kindly\s+|now\s+)?(?:research|search|browse|look\s+up|look\s+into|find|fetch|"
    r"retrieve|scrape|crawl|inspect|check|verify|download|upload|open|read|run|execute|compile|"
    r"build|implement|modify|edit|update|fix|debug|test|deploy|publish|connect|integrate|install|"
    r"configure|send|submit|post|purchase|pay|transfer|book|reserve|delete|remove|maintain|manage|delegate|assign|spawn|click|scroll|fill|interact|"
    r"merge|rebase|commit|push|pull|clone|checkout|branch|stage|tag|revert|cherry-pick)\b|"
    r"\b(?:i\s+want\s+you\s+to|i\s+need\s+you\s+to|please|help\s+me(?:\s+to)?|go\s+ahead\s+and|"
    r"can\s+you|could\s+you|would\s+you|will\s+you)\s+(?:please\s+)?(?:research|search|browse|look\s+up|look\s+into|find|fetch|retrieve|"
    r"scrape|crawl|inspect|check|verify|download|upload|open|read|run|execute|compile|build|"
    r"implement|modify|edit|update|fix|debug|test|deploy|publish|connect|integrate|install|"
    r"configure|send|submit|post|purchase|pay|transfer|book|reserve|delete|remove|maintain|manage|delegate|assign|spawn|"
    r"merge|rebase|commit|push|pull|clone|checkout|branch|stage|tag|revert|cherry-pick)\b|"
    r"\b(?:and\s+(?:then\s+)?|then\s+)(?:run|execute|test|deploy|publish|send|submit|connect|integrate|"
    r"upload|download|delete|remove|book|reserve|maintain|manage|delegate|assign|spawn|merge|rebase|commit|push|pull)\b",
    re.IGNORECASE,
)
_ARTIFACT_CREATION_REQUEST = re.compile(
    r"\b(?:create|generate|render|produce|design|draw|make|build|implement|develop|save|export)\b"
    r".{0,120}\b(?:images?|pictures?|illustrations?|logos?|videos?|animations?|audio|"
    r"graphics?|charts?|diagrams?|flowcharts?|infographics?|drawings?|paintings?|"
    r"movies?|films?|clips?|trailers?|documentaries?|reels?|shorts?|"
    r"websites?|apps?|web\s+apps?|mobile\s+apps?|applications?|games?|software|"
    r"apis?|plugins?|connectors?|tools?|agents?|platforms?|extensions?|modules?|components?|"
    r"source\s+code|scripts?|programs?|utilities|spreadsheets?|workbooks?|presentations?|slides?|slide\s+decks?|"
    r"documents?|reports?|pdfs?|csvs?|files?|folders?|products?|services?|courses?|workflows?|integrations?)\b",
    re.IGNORECASE,
)
_CURRENT_INFORMATION_REQUEST = re.compile(
    r"\b(?:latest|current|today|tonight|right\s+now|recent|this\s+week|this\s+month|"
    r"real[ -]?time|live)\b.{0,100}\b(?:news|price|pricing|rate|weather|market|score|"
    r"schedule|release|version|policy|law|regulation|availability|opening\s+hours|event|"
    r"stock|exchange|currency|product|service|provider|status|forecast)\b|"
    r"\b(?:news|price|pricing|rate|weather|market|score|schedule|release|version|policy|law|"
    r"regulation|availability|opening\s+hours|event|stock|exchange|currency|product|service|"
    r"provider|status|forecast)\b.{0,100}\b(?:latest|current|today|tonight|right\s+now|"
    r"recent|this\s+week|this\s+month|real[ -]?time|live)\b",
    re.IGNORECASE,
)
_STRUCTURED_FINANCIAL_MODEL_REQUEST = re.compile(
    r"\b(?:model|calculate|compute|analy[sz]e|evaluate|compare|forecast|assess)\b"
    r".{0,180}\b(?:investment|cash flows?|npv|irr|discount rate|net present value|"
    r"unit economics|contribution margin|break[ -]?even|fixed costs?|variable costs?|"
    r"customer acquisition cost|lifetime value|cac|ltv|portfolio|valuation)\b|"
    r"\b(?:investment|cash flows?|npv|irr|discount rate|net present value|"
    r"unit economics|contribution margin|break[ -]?even|fixed costs?|variable costs?|"
    r"customer acquisition cost|lifetime value|cac|ltv|portfolio|valuation)\b"
    r".{0,180}\b(?:model|calculate|compute|analy[sz]e|evaluate|compare|forecast|assess)\b",
    re.IGNORECASE,
)
_STATEFUL_WORKFLOW_OUTCOME_REQUEST = re.compile(
    r"\b(?:customer|contact|lead|account|record|database entry|row|invoice|subscription|"
    r"calendar event|event|ticket|task|order|booking|reservation|crm item|user profile)\b"
    r".{0,100}\b(?:must|needs? to|has to|should|is required to)\b"
    r".{0,100}\b(?:be\s+)?(?:ready|available|created|updated|saved|stored|prepared|complete|completed)\b",
    re.IGNORECASE,
)
_EXTERNAL_RECORD_ACTION_REQUEST = re.compile(
    r"\b(?:create|add|update|modify|edit|delete|remove|archive|restore)\b"
    r".{0,100}\b(?:customer|contact|lead|account|record|database entry|row|invoice|"
    r"subscription|calendar event|event|ticket|task|order|booking|reservation|"
    r"product listing|inventory item|user profile)\b|"
    r"\b(?:customer|contact|lead|account|record|database entry|row|invoice|"
    r"subscription|calendar event|event|ticket|task|order|booking|reservation|"
    r"product listing|inventory item|user profile)\b"
    r".{0,100}\b(?:create|add|update|modify|edit|delete|remove|archive|restore)\b",
    re.IGNORECASE,
)
_PRODUCT_LAUNCH_TOOL_REQUEST = re.compile(
    r"\b(?:prepare|identify|develop|build|plan|create|evaluate|compare)\b"
    r".{0,180}\b(?:product launch|launch plan|go[ -]to[ -]market|market entry|"
    r"commercialization|service offering|product deliverables?|launch deliverables?)\b",
    re.IGNORECASE,
)
_QUANTITATIVE_INPUT = re.compile(
    r"(?:[$€£]\s*\d|\b\d+(?:[.,]\d+)?\s*(?:%|usd|eur|gbp|dollars?|euros?|"
    r"per\s+(?:month|year|unit|period)|units?|shares?|years?|months?)\b|"
    r"\b(?:initial investment|cash flows?|discount rate|fixed costs?|variable costs?|"
    r"price per unit|units sold|customer acquisition cost|lifetime value)\b)",
    re.IGNORECASE,
)
_FILE_OUTPUT_REQUEST = re.compile(
    r"\b(?:as|into|to)\s+(?:a\s+|an\s+)?(?:pdf|file|spreadsheet|workbook|presentation|document|csv)\b",
    re.IGNORECASE,
)
_WORKSPACE_RESOURCE_READ_REQUEST = re.compile(
    r"^(?:(?:please|kindly)\s+)?(?:list|show|view|browse|inspect|enumerate|display|open|read|check|find)\b"
    r".{0,120}\b(?:workspace|shared|private)\b.{0,60}\b(?:products?|projects?|assets?|files?|folders?|"
    r"repositories?|agents?|integrations?|tools?|services?|workflows?|documents?|artifacts?)\b|"
    r"^(?:(?:please|kindly)\s+)?(?:list|show|view|browse|inspect|enumerate|display|open|read|check|find)\b"
    r".{0,120}\b(?:products?|projects?|assets?|files?|folders?|repositories?|agents?|integrations?|tools?|"
    r"services?|workflows?|documents?|artifacts?)\b.{0,50}\b(?:in|from|inside|under)\s+(?:the\s+)?"
    r"(?:workspace|shared|private)\b|"
    r"^(?:can|could|would|will)\s+you\s+(?:please\s+)?(?:list|show|view|browse|inspect|enumerate|display|"
    r"open|read|check|find)\b.{0,120}\b(?:workspace|shared|private)\b.{0,60}\b(?:products?|projects?|"
    r"assets?|files?|folders?|repositories?|agents?|integrations?|tools?|services?|workflows?|documents?|artifacts?)\b",
    re.IGNORECASE,
)
_EXTERNAL_RESOURCE_READ_REQUEST = re.compile(
    r"^(?:(?:please|kindly)\s+)?(?:list|show|view|browse|inspect|enumerate|display|open|read|check|find|search|retrieve|fetch)\b"
    r".{0,180}\b(?:commits?|commit history|branches?|tags?|pull requests?|issues?|releases?|"
    r"workflow runs?|repository|repositories|repos?|repository tree|repository files?|repo files?|code files?|"
    r"repository contents?|directory contents?|git history|git log|project files?)\b|"
    r"^(?:can|could|would|will)\s+you\s+(?:please\s+)?(?:list|show|view|browse|inspect|enumerate|display|open|read|check|find|search|retrieve|fetch)\b"
    r".{0,180}\b(?:commits?|commit history|branches?|tags?|pull requests?|issues?|releases?|"
    r"workflow runs?|repository|repositories|repos?|repository tree|repository files?|repo files?|code files?|"
    r"repository contents?|directory contents?|git history|git log|project files?)\b",
    re.IGNORECASE,
)


_EVIDENCE_REVIEW_REQUEST = re.compile(
    r"\b(?:review|critique|audit|evaluate|validate)\b.{0,140}\b"
    r"(?:findings?|analysis|reports?|documents?|deliverables?|results?|evidence|research|"
    r"code|implementation|proposals?|plans?|drafts?|outputs?|workflows?|models?|designs?|"
    r"source\s+code|changes|pull\s+requests?)\b|"
    r"\b(?:findings?|analysis|reports?|documents?|deliverables?|results?|evidence|research|"
    r"code|implementation|proposals?|plans?|drafts?|outputs?|workflows?|models?|designs?)\b"
    r".{0,100}\b(?:review|critique|audit|assessment|evaluation)\b",
    re.IGNORECASE,
)


_MARKET_ASSESSMENT_REQUEST = re.compile(
    r"\\b(?:assess(?:ing)?|analy[sz](?:e|ing)|evaluat(?:e|ing)|estimate(?:d|s|ing)?|"
    r"quantify|size|forecast|profile|map|compare|benchmark|study)\\b"
    r".{0,140}\b(?:markets?|industr(?:y|ies)|sectors?|competitive\s+landscape|market\s+conditions|"
    r"market\s+trends|market\s+size|market\s+structure)\b|"
    r"\b(?:markets?|industr(?:y|ies)|sectors?|competitive\s+landscape)\b"
    r".{0,100}\b(?:assessment|analysis|evaluation|profile|study)\b",
    re.IGNORECASE,
)


_CONDITIONAL_CONNECTION_STATUS_REQUEST = re.compile(
    r"\b(?:if|when)\b.{0,120}\b(?:not\s+(?:logged|signed)\s+in(?:to)?|"
    r"not\s+authenticated|not\s+connected|logged\s+out|signed\s+out|disconnected)\b"
    r".{0,140}\b(?:login|log\s+in|sign\s+in|reconnect|authentication|connection)\b|"
    r"\b(?:check|verify|show|tell(?:\s+me)?|confirm|inspect)\b.{0,120}\b"
    r"(?:whether|if)\b.{0,80}\b(?:logged\s+in|signed\s+in|authenticated|connected)\b|"
    r"\b(?:check|verify|show|tell(?:\s+me)?|confirm|inspect)\b.{0,100}\b"
    r"(?:login|sign[ -]in|authentication|connection)\s+(?:status|state)\b",
    re.IGNORECASE,
)


_CHAINED_ARTIFACT_ACTION = re.compile(
    r"\b(?:and|then)\b.{0,80}\b(?:create|generate|render|produce|design|draw|make|build|implement|develop)\b"
    r".{0,120}\b(?:images?|pictures?|illustrations?|logos?|videos?|animations?|audio|graphics?|"
    r"movies?|films?|clips?|trailers?|games?|software|apis?|plugins?|tools?|agents?|apps?|"
    r"websites?|source\s+code|scripts?|files?|products?|services?)\b",
    re.IGNORECASE,
)


def task_requires_tool_execution(task: str) -> bool:
    """Route requests to tools only when the requested outcome needs external execution.

    Ordinary explanations, calculations, translations, drafts, and other text
    deliverables should go straight to text completion. Explicit research, live
    information, file/software actions, integrations, external actions, and
    generated non-text artifacts use the tool-capable execution loop.
    """
    normalized = re.sub(r"\s+", " ", str(task or "")).strip()
    if not normalized:
        return False
    has_explicit_action = bool(_TOOL_ACTION_REQUEST.search(normalized))
    has_artifact_creation = bool(_ARTIFACT_CREATION_REQUEST.search(normalized))
    has_current_information = bool(_CURRENT_INFORMATION_REQUEST.search(normalized))
    has_url = bool(re.search(r"https?://|\bwww\.", normalized, re.IGNORECASE))
    has_file_output = bool(_FILE_OUTPUT_REQUEST.search(normalized))
    has_chained_artifact_action = bool(_CHAINED_ARTIFACT_ACTION.search(normalized))
    has_workspace_resource_read = bool(_WORKSPACE_RESOURCE_READ_REQUEST.search(normalized))
    has_external_resource_read = bool(_EXTERNAL_RESOURCE_READ_REQUEST.search(normalized))
    has_connection_status_request = bool(
        _CONDITIONAL_CONNECTION_STATUS_REQUEST.search(normalized)
    )
    has_market_assessment_request = bool(
        _MARKET_ASSESSMENT_REQUEST.search(normalized)
    )
    has_evidence_review_request = bool(
        _EVIDENCE_REVIEW_REQUEST.search(normalized)
    )
    # "Review ..." is also a natural-language/explanatory prefix in the
    # broad text-intent matcher below. An explicit request to review concrete
    # evidence must take precedence; explanatory "Explain how to review ..."
    # requests must not.
    has_direct_evidence_review_action = bool(
        has_evidence_review_request
        and re.match(
            r"^(?:(?:please|kindly)\s+)?(?:review|critique|audit|evaluate|validate)\b|"
            r"^(?:can|could|would|will)\s+you\s+(?:please\s+)?"
            r"(?:review|critique|audit|evaluate|validate)\b",
            normalized,
            re.IGNORECASE,
        )
    )
    if has_direct_evidence_review_action:
        return True
    has_browser_interaction_request = bool(re.search(
        r"\b(?:use|operate|control)\s+(?:the\s+)?(?:computer|browser)\b|"
        r"\b(?:click|scroll|fill|interact)\b.{0,100}\b(?:browser|computer|website|webpage|interface|field)\b",
        normalized,
        re.IGNORECASE,
    ))
    has_structured_financial_model = bool(
        _STRUCTURED_FINANCIAL_MODEL_REQUEST.search(normalized)
        and _QUANTITATIVE_INPUT.search(normalized)
    )
    has_product_launch_tool_request = bool(
        _PRODUCT_LAUNCH_TOOL_REQUEST.search(normalized)
    )
    has_external_record_action = bool(
        _EXTERNAL_RECORD_ACTION_REQUEST.search(normalized)
    )
    has_stateful_workflow_outcome = bool(
        _STATEFUL_WORKFLOW_OUTCOME_REQUEST.search(normalized)
    )
    has_media_assembly = bool(
        re.search(r"\b(?:film|movie|montage|trailer|documentary|video|clip)\b", normalized, re.IGNORECASE)
        and re.search(r"\b(?:assemble|edit|stitch|combine|concatenate|put together)\b", normalized, re.IGNORECASE)
    )
    if _EXPLANATORY_TEXT_REQUEST.match(normalized):
        has_chained_side_effect = bool(re.search(
            r"\b(?:and|then)\s+(?:send|submit|post|purchase|pay|transfer|book|reserve|"
            r"delete|remove|deploy|publish|connect|integrate|install|configure|delegate|assign|spawn|merge|rebase|commit|push|pull)\b",
            normalized,
            re.IGNORECASE,
        ))
        return bool(
            has_current_information
            or has_url
            or has_file_output
            or is_product_or_service_build_task(normalized)
            or has_chained_side_effect
            or has_chained_artifact_action
            or has_structured_financial_model
            or has_product_launch_tool_request
            or has_external_record_action
            or has_workspace_resource_read
            or has_external_resource_read
            or has_connection_status_request
        )
    return bool(
        has_explicit_action
        or has_artifact_creation
        or has_current_information
        or has_url
        or is_product_or_service_build_task(normalized)
        or is_external_connection_task(normalized)
        or has_structured_financial_model
        or has_product_launch_tool_request
        or has_external_record_action
        or has_stateful_workflow_outcome
        or has_browser_interaction_request
        or has_media_assembly
        or has_workspace_resource_read
        or has_external_resource_read
        or has_connection_status_request
        or has_market_assessment_request
        or has_evidence_review_request
        or is_media_production_task(normalized)
    )


def task_requires_model_planning(task: str) -> bool:
    """Keep model-written planning for complex/tool work; use the kernel plan for simple text tasks."""
    raw_task = str(task or "")
    normalized = re.sub(r"\s+", " ", raw_task).strip()
    if task_requires_tool_execution(normalized):
        return True
    if not normalized:
        return False
    if "\n" in raw_task or re.search(r"(?:^|\s)(?:[-*+]\s|\d+[.)]\s)", raw_task):
        return True
    words = re.findall(r"[^\W_][\w'-]*", normalized)
    return len(normalized) > 320 or len(words) > 48 or len(classify_capability_domains(normalized)) > 1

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
    if is_product_or_service_build_task(normalized_task):
        lines.extend((
            "Product and service delivery contract (applies regardless of agent specialty)",
            *[f"- {principle}" for principle in PRODUCT_SERVICE_DELIVERY_PRINCIPLES],
        ))
    if is_external_connection_task(normalized_task):
        lines.extend((
            "External integration and connection contract",
            *[f"- {principle}" for principle in EXTERNAL_CONNECTION_PRINCIPLES],
        ))
    if is_media_production_task(normalized_task):
        lines.extend((
            "Media creation, filmmaking and video-production contract",
            *[f"- {principle}" for principle in MEDIA_PRODUCTION_PRINCIPLES],
        ))
    return "\n".join(lines)[:11000]

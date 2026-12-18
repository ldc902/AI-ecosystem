- This is a real-world, large-scale project, not a demo project. Its development and deployment must be approached with substantial investment and resources
- The system architecture must integrate advanced, modern, and powerful technologies
- The system must enable the development of a self-sustaining, fully autonomous AI ecosystem that operates independently with minimal human intervention.
- Each agent owns 1 private repository, which can only be accessed and used by that agent itself. Data in the repository can be contributed by agents or users
- A shared repository for all agents: allows all agents in the workflow to share and use the data in the repository. Data in the repository can be contributed by agents or users
- A shared repository for a group of agents in the workflow: allows a group of agents in the workflow to share and use the data in the repository. The repository can be created automatically (by an agent) or manually (by a user). Data in each repository can be contributed by agents or users
- When an agent receives a query, it must first analyze, evaluate, and develop a plan, strategy, etc., for the purpose, requirements, problem, etc., of the query before proceeding with subsequent actions
- Each agent must retain the context and query history of its own workflow and working session
- Every agent is a general-purpose autonomous executor. This capability contract applies regardless of the agent's display name, specialty, role, preset, or position in a workflow. A specialty guides emphasis and domain context; it must never become a hard capability ceiling or a reason to refuse a task that the agent can perform with its available tools and safe operating boundaries.
- Each agent must operate independently and proactively, analyze and evaluate the request, form a strategy and executable plan, carry out the work, verify material outcomes, and clearly report results and remaining blockers.
- Every agent must be able to execute most tasks within the workspace's enabled capabilities, including:
  - Researching topics, current information, technical documentation, standards, APIs, and source code
  - Analyzing, evaluating, forecasting, comparing scenarios, and developing business, technical, product, investment, and implementation strategies
  - Designing and creating concepts, user experiences, visual assets, architecture, prototypes, and production deliverables
  - Writing, testing, debugging, refactoring, and integrating code; connecting source repositories, software, APIs, MCP servers, OpenAPI services, and plugins
  - Building and improving software, websites, applications, games, digital services, workflows, and automation
  - Creating images, illustrations, animations, films, videos, and other media assets
  - Producing complete written deliverables, including email drafts, letters, reports, proposals, plans, specifications, and documentation
  - ...
- Shared capabilities must not be assigned exclusively by agent specialty. Each agent should receive the relevant tools enabled for the workspace and dynamically discovered for the task, including research, coding, product-building, financial modelling, repository, browser, media-generation, and connected-service capabilities. The runtime must continue enforcing workspace configuration, per-agent grants, provider availability, budgets, and explicit user-authorization requirements for external side effects.
- Native creative-generation operations such as MP4 video generation are task-scoped capabilities, not persistent connector write grants. They may be exposed only when the configured provider is available, the agent's operation access is enabled, and the original user-authored task explicitly requests that media output. Delegated child-agent wording alone must not authorize a billable generation call. Ordinary external mutations continue to require their saved per-agent write grants.
- When a needed tool or integration is unavailable, an agent must not stop merely because the task is outside its specialty. It should research relevant documentation, discover a suitable supported API/MCP/OpenAPI service where appropriate, use an authorized alternative or produce the portions it can complete locally, and state the exact dependency or permission that remains unavailable. It must never invent a tool, credential, successful execution, or external result.
- Financial analysis and investment modelling may include assumptions, forecasts, scenario comparisons, sensitivity analysis, and risk assessment. Actual trades, transfers, purchases, or other financial commitments require the applicable explicit user authorization, configured provider, and permission gates; a general request to analyze or plan does not authorize a transaction.
- Preparing an email or other communication is a writing task and must produce the complete draft. Sending is a separate external action: it is allowed only when the user explicitly requests sending, the recipients are named in the original user-authored task, and the configured sending integration and permission checks allow it. Drafting alone must never trigger sending.
- Within a workflow, the (query, context, response, memory) of an agent will be added to the context of the agent directly connected immediately after it (if any)
- Two forms of agent operation can coexist within a workflow:
- Agents operating independently.
- Agents connected to one another (through 2 nodes on each agent. The left node is the input, and the right node is the output)
- The workflow has a mode button (shared by all agents within a workflow) that allows an agent to automatically create child agents to support the parent agent's operations (such as searching, analyzing, compiling statistics, evaluating, approving, etc.). The parent agent will automatically assign tasks to its child agents by providing a query for each child agent. The number of child agents that can be created automatically is subject to a predefined limit. The parent agent itself is responsible for establishing and adjusting the connections and dependencies between itself and its child agents.
- Unsupervised mode: the workflow automatically stops as soon as its execution flow ends and a result is returned
- Supervised mode: this is the system's primary operating mode, in which agents within a workflow form an AI ecosystem. The results must be evaluated, reviewed, and approved by agents (either manually created by the user or automatically created by parent agents) before being submitted to the user for approval. If the user approves, the workflow stops. If the user does not approve, the user provides feedback, and the agent analyzes it and returns the revised result to the appropriate agent responsible for that task
- The directives above are mandatory but do not constitute limitations. They can be extended, supplemented, or upgraded throughout the development of the AI ecosystem
- Suggested technologies: LangChain, LangGraph, LangSmith, OpenStack, n8n.io, Railway.com, Dify.ai, fal.ai, OpenHands, LiteLLM.ai, Claude, cloud services, etc.

## Universal general-purpose agent execution contract

Every agent receives the same general-purpose execution contract at runtime, regardless of its display name, specialty, preset, or workflow position. The contract is guidance, not a permission grant.

The contract directs each agent to:
- Own the requested end state and produce deliverables when authorized tools can do so, rather than stopping at advice.
- Prefer independent execution when capable; delegate only when parallelism, distinct expertise, independent review, or workload reduction materially helps.
- Identify missing capabilities and inspect available tools before discovering a suitable MCP service or public API, or building a local alternative.
- For monetization goals, consider the complete lifecycle: demand discovery, market validation, model selection, unit economics, product/offer creation, authorized launch, customer service, actual cash measurement, and evidence-led optimization.
- Verify material outcomes, distinguish forecasts from actual results, preserve completed work, and report precise blockers.
- Respect runtime permissions, owner approvals, budgets, privacy, law, and third-party platform terms.

The runtime also classifies task-relevant capability domains for planning context. This classification is descriptive only: it is not a role allowlist, a tool catalogue, or a source of authority. The actual tools and permissions supplied to each run remain the execution source of truth.

## Autonomous income discovery and opportunity evaluation

The ecosystem's income objective is broader than business ownership. Agents should discover and evaluate lawful paid employment, freelance and contract work, one-off paid tasks and bounties, professional services, digital products and software, content and royalties, licensing and intellectual property, paid research and permitted data work, commerce and resale, affiliate and referral work, resource provision, prizes and rewards, and other legitimate opportunities found through current evidence. This catalogue is a discovery aid, not an exhaustive allowlist.

Income-focused tasks receive an additional runtime discovery contract. The contract asks agents to identify the source, eligibility, deliverable, payer, payment terms and timing, required skills, estimated time, direct costs, platform fees, payment reliability, downside risks, compliance constraints, and whether independent execution or agent collaboration is preferable. English and Vietnamese income-intent phrases are recognized so ordinary requests to kiếm tiền or tạo thu nhập activate this broader planning guidance.

The shared `evaluate_income_opportunity` primitive computes expected gross compensation, estimated net before tax, risk-adjusted net, and risk-adjusted hourly estimates from explicit inputs. It validates non-negative amounts and bounded probabilities, marks unlawful or platform-noncompliant opportunities ineligible, and always distinguishes estimates from verified received income. Its score is decision support only: it does not verify an offer, prove payment, provide investment advice, or authorize purchases, subscriptions, investments, transfers, messages, publication, or other external actions.

Agents must never optimize for gross payout alone. They should weigh evidence quality, eligibility, probability of success, payment reliability, time-to-payment, costs, fees, feasibility, downside, and required approvals. Fraud, deception, fabricated credentials or work evidence, unlawful activity, and violations of platform terms are out of scope.

### Evidence-backed income discovery runtime

The read-only `income_discovery_runtime` module defines a source-adapter contract so independent job boards, freelance marketplaces, bounty sources, research panels, creator/licensing services, and future connected providers can be queried through one normalized interface. It does not claim exhaustive source coverage and does not invent missing payout or eligibility data. Each accepted listing must carry a public HTTP(S) source URL, an explicit payout currency, a positive time estimate, and transparent scoring inputs; source title, excerpt, discovery timestamp, payment terms, eligibility, and capability requirements are retained as provenance.

Discovery runs adapters concurrently, deduplicates by source URL, isolates provider failures, and ranks only as decision support. It is read-only: finding or ranking an opportunity does not apply, accept terms, send a message, buy access, invest, publish, or authorize any other external write. Those actions remain subject to the original user task, connected-tool grants, budget limits, and approval gates.

The opportunity lifecycle is explicit: discovered -> assessed -> eligible -> prepared -> approval_required / applied / accepted -> in_progress -> completed -> approved_for_payment -> received -> reconciled. Rejected, expired, and withdrawn are terminal outcomes. The runtime rejects illegal state jumps and requires evidence before payment approval, receipt, or reconciliation. Approval to pay is not the same as money received; only receipt evidence can mark income as verified, and reconciliation records the independent ledger match.

The orchestrator now attaches the live public-page evidence gathered during its normal bounded research loop to income-focused analysis. This keeps source discovery inside the existing research and tool-permission architecture rather than creating a parallel crawler. Retrieved pages are explicitly marked untrusted; the agent must cite source URLs and leave payout, currency, eligibility, deadlines, fees, and payment terms unknown when the page does not establish them. The evidence-context builder is bounded by source count and total prompt size.

Payment receipt is a stronger state than an opportunity listing or a provider's approval notice. The lifecycle transition requires an explicit trusted payment-verifier signal before setting `actual_income_verified`; a free-text claim alone is insufficient. Reconciliation can only follow an already verified receipt.


### Income leads with incomplete compensation details

General web research often finds legitimate-looking work listings before a page discloses pay, currency, time commitment, or eligibility. The read-only `discover_income_leads` path preserves these as evidence-backed leads instead of silently discarding them. Missing economics remain `null`; partial records are not scored as offers, do not become proof of eligibility, and never count as earned or received income. Once reliable source evidence supplies payout, currency, and effort estimates, a lead can be assessed through the stricter opportunity-normalization and scoring path. Lead discovery remains read-only and is not authorization to apply, contact a payer, purchase access, or accept work. The orchestrator also converts retrieved public web research pages into structured, unscored lead records with source URL and evidence ID, then supplies those records alongside the bounded page excerpts to the income-analysis phase. It does not infer compensation from titles or snippets. The URL normalizer rejects local hostnames and non-public IP literals; source content remains untrusted.

# Current project state

**As of:** 2026-12-21  
**Active development branch:** `eco44`  
**Base:** `main`  
**Latest verified code head:** `7e2d85f0af937520f9e8a0c3e690599e6c0b3e09`

This page is the sole current progress record. It replaces historical progress notes without restoring deleted snapshots. The mandatory owner directive at [direct-instructions-from-the-owner.md](direct-instructions-from-the-owner.md) remains authoritative and is intentionally preserved.

## Executive status

The repository already contains a substantial self-hosted multi-agent application foundation. The current work continues on `eco44`, which was synchronized with `main` before this change. The system is suitable for continued integration testing and controlled deployment preparation; it is **not yet certified as production-ready or autonomously operating at large scale**. A running deployment still requires operator-supplied providers, connected services, production secrets, infrastructure, and end-to-end validation.

## Owner-requirement coverage

| Owner requirement | Current implementation evidence | Status |
|---|---|---|
| An agent-private data repository for each agent | `WorkspaceRepository` agent scope, unique owner constraint, automatic private-repository provisioning on agent creation, repository access operations | Implemented in application logic; validate populated deployment data |
| Shared repositories for workflows, groups, and all agents | Repository scopes include `group`, `workspace`, `user_shared`, and `ecosystem`; membership/authorization and file versioning are present | Implemented in application logic |
| Repository for connected tools | Shared integration inventory stores MCP/OpenAPI connections, tool definitions, health state, encrypted credentials, and per-agent access grants | Implemented in application logic |
| Independent and connected agents | Independent agent-run endpoint and directed workflow connections/handoffs | Implemented in application logic |
| General-purpose agent capability | Shared universal execution contract, non-exhaustive capability routing, tool discovery, MCP/OpenAPI and native integrations | Implemented as a general-purpose framework; actual reach depends on connected providers/tools |
| Analyze, evaluate, plan, strategize before execution | Universal agent contract and structured task-planning/acceptance-criteria helpers | Implemented in agent instructions and planning pipeline |
| Session context and query history | Workflow sessions, run records, agent-private memory, workflow memory, durable checkpoints, and execution history | Implemented in application logic |
| Pass query, context, response, and memory downstream | Workflow handoff envelopes, upstream-context construction, and workflow memory | Implemented in workflow runtime; validate with real multi-agent runs |
| Parent-created child agents with bounded delegation | Child-agent creation, task contracts, dependency ordering, configurable creation mode, and a hard workflow-agent ceiling | Implemented in application logic |
| Unsupervised and supervised modes | Unsupervised default; supervised independent review plus user approval/revision routing | Implemented in application logic |
| Monetization-oriented ecosystem | Income discovery and qualification, owner-confirmed submission/delivery steps, invoice handling, signed payout webhook validation, and a ledger that distinguishes pending/failed/reversed/verified funds | Core lifecycle implemented; provider and live-money verification remains |
| Do not introduce capability restrictions without owner approval | Universal contract treats labels as non-exhaustive guidance, not an allowlist. No new task-domain restrictions are introduced by this work. Existing per-tool authorization and external-write approval controls remain operational controls. | Preserved; obtain owner approval before changing capability boundaries |

## Kernel and operational work in this update

- Added an operator-facing `GET /api/v1/readiness` report for database reachability, migration-head alignment, enabled agents, configured model providers, connected tools, repository inventory, and workflow mode.
- Hardened private-repository readiness accounting: it now counts repositories owned by **enabled agents**, rather than comparing all agent-scoped repositories against enabled-agent count. The report exposes the number of enabled agents covered, the missing count, and a non-blocking coverage status without returning agent IDs or repository contents.
- Kept repository coverage as a diagnostic warning rather than an execution gate because the runtime can provision private repositories on agent creation/use. The readiness report does not invent authorization or alter agent capabilities.
- Added focused readiness tests for full coverage, stale schema, unknown mode, and cases where repositories belonging to disabled agents would otherwise hide a gap.
- Aligned `execution_ready` with the runtime's exact model-provider lookup: an enabled agent counts as compatible only when the prefix before the first slash in its selected model matches an enabled provider with the provider-specific configuration required by the runtime.
- Non-Ollama LLM providers require a non-empty persisted credential field; Ollama requires a non-empty API base URL and does not require an API key. Incomplete mappings are reported as diagnostic counts and warnings; correctly configured agents can still execute. No agent task domains or general-purpose capabilities are restricted.
- Readiness now decrypt-tests saved credentials for the exact enabled provider records preloaded by the normal workflow orchestrator: enabled-agent model prefixes plus the shared OpenAI, fal.ai, Resend, and GitHub adapters. It never returns or logs plaintext credentials.
- An unreadable encrypted credential among those preloaded records is reported as a count and integrity status and makes `execution_ready` false, because the orchestrator decrypts all of those records before beginning an ordinary workflow. Model-provider counts still exclude service-only adapters.
- Ollama requires a non-empty API base URL and may omit its API key. If an optional key is stored, it must be decryptable because the runtime still attempts to decrypt it. For other model providers, a successfully decrypted non-empty key is required.
- This validates Fernet decryption and stored configuration only; it does not prove a third-party service accepts the credential, that its network endpoint is reachable, or that model inference succeeds. No agent task-domain or general-purpose capability restrictions were added.
- Added a SQLite-backed recovery test that begins with unreadable model, Ollama, and shared fal.ai credentials, then repairs them independently and verifies that execution readiness remains false until the runtime's entire preload set is decryptable. Privacy assertions confirm that metadata is visible but plaintext keys and test credentials are not.

## Income task interpretation and supervised-workflow recovery

- Refined income-intent detection to recognize explicit earning goals and concrete paid-work signals without treating broad capability words such as plugin, investment, job queue, revenue dashboard, or profit analysis as an income objective.
- Added media-title disambiguation: requests to summarize or identify a documentary, film, or book are not treated as income goals merely because the title contains “Let's Make Money”; paid jobs in the film industry and explicit film/book monetization remain eligible income requests.
- Added a bounded income research-query guard. A model-proposed media-only search direction is discarded in favor of the actionable income-discovery query; a relevant direction such as remote jobs in film production or licensing work is preserved.
- Added the income-discovery contract to the planning and execution context. The deterministic income fallback plan now includes concrete deliverables for current opportunities, payers, work, eligibility, compensation, fees, payout, risks, estimates, source evidence, and a safe next step.
- Added a kernel enforcement step after model-plan validation and before execution: if a structurally valid model plan omits those income acceptance criteria, the kernel appends them to the plan used by work execution and downstream verification. If bounded plan constraints prevent safe enrichment, it falls back to the task-specific income plan.
- Added one bounded no-tools verifier repair for invalid JSON or valid JSON that omits one or more required acceptance criteria. The kernel still fails closed if the repaired assessment is invalid, incomplete, or unsupported.
- Added one bounded reviewer-format repair when the independent supervisor omits its required review sections or exact verdict line. The deterministic execution-integrity gate still forces REVISE when any work step is partial or failed; a formatting repair cannot override that gate.
- Added regression coverage for the documentary-title confusion, unrelated engineering and financial-reporting tasks, background-job scheduling, media-only search drift, generic model plans missing income criteria, valid JSON missing verifier checks, and incomplete reviewer output.

These changes improve task understanding and evidence requirements; they do not themselves discover a verified paying customer, generate income, confirm a user's eligibility, or authorize spending, applications, publication, trades, payments, or transfers. Live opportunities and any consequential external steps still require current source verification, configured services, explicit authorization, and the applicable approval controls.

## Architecture in the current codebase

- **Application/API:** FastAPI service, SQLAlchemy async persistence, Alembic migrations, and a Next.js frontend.
- **Model access:** LiteLLM-based provider abstraction, with optional local Ollama service.
- **Agent runtime:** shared general-purpose contract, capability routing, planning and verification helpers, connected workflow orchestration, resumable runs, and bounded child-agent delegation.
- **Memory and repositories:** PostgreSQL-backed agent/workflow memory, private and shared repositories, immutable file versions, saved workflow sessions, and checkpoints.
- **Tool ecosystem:** MCP registry and OpenAPI integration inventory, tool catalog, per-agent operation grants, encrypted service credentials, and audited external actions.
- **Commercial workflows:** income opportunity evaluation, explicit owner checkpoints for consequential commercial steps, invoice lifecycle, webhook verification, and payout ledger.
- **Execution isolation:** Docker Compose services include an isolated networkless sandbox and a browser worker behind an egress proxy.

The codebase reuses established infrastructure rather than claiming that every suggested platform is deployed. LangGraph, Dify, n8n, and hosted agent platforms remain candidates for specific integrations, not asserted runtime dependencies.

## Latest verified increment — 2026-12-21

- Commit `ee47d1b18ed1581935f782182e14f6cb3d6af1c5` introduced exact enabled-agent private-repository coverage in the readiness report.
- Commit `b5b92e289ec6006ed1900975ce7701dc9a83eca2` added endpoint/middleware tests for API-key protection, stale-schema HTTP 503, database-unavailable HTTP 503, and metadata-only repository coverage.
- Commit `7c31f26382ca49296ec1ea11410218b9f6aa1882` added a SQLite-backed endpoint test proving that a disabled agent's private repository cannot make enabled-agent coverage appear complete.
- Commit `3940bcbac375454fa0a4abe4a07af36cfa58c8ce` aligned execution readiness with each enabled agent's selected model-provider prefix and added explicit compatible/unmatched agent diagnostics.
- Commit `93b0416f2c576dcf6fab953221b16f0ed49c8cc8` corrected endpoint test fixtures for the separate model/provider inventory queries.
- Commit `faf6f4d6bf429db0065eb0d2011ca4389de3b655` made readiness provider-specific: Ollama needs its API base URL even if no key is stored.
- Commit `31f6bf5f5c42900e1d5d0ee7da9bc6b9a3bcac78` introduced encrypted-provider credential decryption checks; `b2ba06c6fa943eeab0f00dbd6d86f73ca16df7cd` aligned them with the full provider preload set used by the runtime, including shared adapters, and made unreadable stored credentials block execution readiness.
- Commits `6012f7ab7295423a2fbf2c45974bfda6c79eb116`, `2a3063be2cdf2636d8fba703d9764995aa61d548`, and `9549df459da3f9d731fb09dadc55a8d6331c08b7` expanded recovery/privacy regression coverage and removed over-broad assertions that confused safe integrity metadata with secret values.
- Both GitHub Actions push validation and pull-request validation for `9549df` completed successfully. Backend tests, SQLite/PostgreSQL migration and recovery checks, frontend type-checking, production build, Next.js server/API proxy smoke test, and standalone Docker image build/smoke test passed.
- The public browser and isolated sandbox smoke jobs were skipped by component filters. Their absence is not a passing result.
- Code head `7e2d85f0af937520f9e8a0c3e690599e6c0b3e09` adds income-intent disambiguation, media-safe research-query construction, kernel-enforced income acceptance criteria for generic model plans, and bounded verifier/reviewer format recovery.
- GitHub Actions push validation [run 50719853275](https://github.com/ldc902/AI-ecosystem/actions/runs/50719853275) and pull-request validation [run 50719858452](https://github.com/ldc902/AI-ecosystem/actions/runs/50719858452) both completed successfully for `7e2d85f`. The full backend suite, SQLite/PostgreSQL migration and recovery checks, frontend type-check, Next.js production build, server/API rewrite smoke test, standalone Docker build, and Docker/API proxy smoke test passed.
- Browser and sandbox smoke jobs were skipped by component filters in these backend-focused changes and still require explicit validation.

## Verification and limitations

The current readiness endpoint reports database/schema readiness separately from execution readiness. Execution readiness validates enabled-agent model-prefix compatibility and Fernet-decryptability of provider credentials in the workflow runtime's preload set. It does not verify third-party credential acceptance, service availability, network reachability, or successful inference. A green schema or execution status does not prove that external tools, OAuth, payout providers, production networking, backups, monitoring, or business workflows are correctly configured.

This environment could not run a local clone or local test suite because outbound DNS access to GitHub was unavailable. Verification was performed through the repository state and the two successful GitHub Actions runs linked below. Production and live-provider validation remain outstanding.

Latest successful push validation: [GitHub Actions run 50719853275](https://github.com/ldc902/AI-ecosystem/actions/runs/50719853275).  
Latest successful pull-request validation: [GitHub Actions run 50719858452](https://github.com/ldc902/AI-ecosystem/actions/runs/50719858452).

## Remaining work before production operation

1. Run browser and sandbox smoke validation explicitly; the latest component-filtered CI runs skipped those jobs.
2. Deploy into a controlled environment with production-grade secrets, HTTPS/reverse proxy, exact CORS origins, database backups, restore drills, monitoring, retention controls, and capacity limits.
3. Configure at least one real model provider, OAuth applications, and the tools required by each workflow. Verify service permissions and credential rotation.
4. Exercise independent runs, chained handoffs, private/group/shared repository isolation, bounded child-agent creation, supervised review/revision loops, resumable failures, and concurrent workflows against a real database.
5. Validate external write approvals, recurring schedules, signed payout webhooks, payout reconciliation, and all live payment/provider terms in a sandbox before enabling customer-facing operation.
6. Conduct load, security, tenant-isolation, disaster-recovery, cost, and abuse testing before describing the ecosystem as large-scale or self-sufficient in production.

## Documentation hygiene

The old `docs/PROGRESS.md`, `docs/PROJECT-STATUS.md`, and `docs/ARCHITECTURE.md` snapshots remain deleted. This page is the only current status record; historical Git commits remain available for audit. The owner directive is not a progress record and must not be deleted.

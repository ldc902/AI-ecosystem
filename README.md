# AI Ecosystem

A self-hosted, multi-agent workspace for creating general-purpose agents, connecting them into directed workflows, delegating bounded work to child agents, and running supervised or unsupervised operations. It includes persistent agent/workflow memory, a connected-tools catalog, scoped repositories, and evidence-gated income and payout workflows.

## Current project status — `eco45`

**Updated: 2026-12-24.** The current `eco45` implementation status, owner-requirement coverage, verification evidence, monetization blockers, and production gaps are maintained in [docs/eco45-progress.md](docs/eco45-progress.md). Superseded progress snapshots have been removed; the mandatory owner directive remains preserved.

### Implemented core

- **General-purpose agent kernel:** a shared universal execution contract requires agents to analyze, evaluate, plan, choose a strategy, execute, verify, remember, and report. Capability-domain labels are non-exhaustive routing hints, not role restrictions or an allowlist.
- **Independent and connected operation:** agents can run independently or participate in directed workflows with explicit input/output connections, dependency ordering, cycle checks, and upstream handoff context.
- **Parent/child delegation:** agents can create child agents, assign each a concrete query and acceptance contract, connect dependencies, and work in bounded parallel waves subject to runtime capacity limits. Multi-coordinator parent spawning and independent child execution have a synchronization-based concurrency regression test, not a scheduler-dependent sleep assertion.
- **Durable context and memory:** agent-private and workflow memory, saved workflow snapshots, handoff envelopes, run checkpoints, worker leases, retry/recovery guards, and execution history preserve continuity across runs.
- **Supervised and unsupervised workflows:** unsupervised is the default. Supervised workflows add an independent review stage and a user approval/revision gate that routes requested changes back into the workflow.
- **Repositories and tools:** data repositories support agent-private, group, workspace, user-shared, and ecosystem scopes. MCP-registry and OpenAPI integrations are catalogued centrally and access is granted per agent; discovering a tool does not automatically authorize it.
- **Product verification:** the network-disabled sandbox compiles/tests/runs supported Python and Node projects, builds offline Node packages, and provides `html_check` for one page or an entire saved site. It detects duplicate HTML element IDs, broken local page/download links and anchor fragments, then recursively follows linked CSS `@import` and `url()` dependencies to detect missing image/font/style assets and workspace escapes. The separate `node_dependency_check` scans JavaScript/TypeScript source files for literal relative/root-local ES imports, re-exports, dynamic imports and CommonJS requires, resolving local files without installing packages or accessing the network. These static checks do not execute page scripts or claim full language/bundler compatibility. The `openapi_check` action validates selected OpenAPI 3.0/3.1/3.2 JSON or YAML contracts, common operation/response/parameter/request-body/security structure, and local `$ref` targets without network access. It is a structural check, not full specification-schema validation or a live API test. The `document_check` action parses saved Markdown, text, CSV/TSV, JSON/YAML, XML, TOML and INI artifacts; it flags malformed syntax, duplicate structured-data keys, Markdown fence/heading issues, and inconsistent table headers/row widths. It is a bounded text-document check, not a semantic content review, spreadsheet recalculation, office-file validator or PDF validator. The `api_smoke_test` action starts a saved Python or Node API on a temporary loopback-only port and runs up to 20 bounded HTTP cases from a JSON test manifest, asserting response status, headers and JSON/text content. When the manifest references an OpenAPI document, each case is cross-checked against the declared path, method and expected response status before execution. It does not contact external URLs, install packages, or deploy the app; Python APIs must run with available runtime packages and listen using the supplied `HOST`/`PORT` environment variables. Every isolated product check also records a deterministic SHA-256 fingerprint for the exact saved file revision; agents can use `get_workspace_product_check_history` to review prior results and see whether each check still matches the current revision.
- **Diversified revenue strategy engine:** broad income tasks receive a kernel-enforced strategy contract that compares materially different routes: software/SaaS and digital products, productized services, commerce/distribution, marketplaces/brokerage, partnerships/affiliates, content/licensing, and resource provision. Paid jobs and contracts are emphasized when explicitly requested, not treated as the default revenue strategy. Every route must identify a real buyer, source-backed demand, monetization event, acquisition channel, costs, contribution margin, first-sale experiment, payout conditions, and legal/platform risks. The contract distinguishes sourced opportunities from agent-generated hypotheses, keeps unknown economics unknown, and separates buyer validation, delivery, receivables, reconciled cash, and verified net profit. The strategy contract guides planning; it does not itself prove market demand or authorize external actions.
- **Tangible private business-validation delivery:** for a broad non-job income objective, the kernel directs the agent to choose the smallest credible model and create a usable deliverable, not stop at research or a business-plan-only response. Depending on the model, this can be a narrow runnable prototype/demo, a finished digital-product sample, a productized-service sample plus reusable templates and delivery SOP, or a sourcing/partner evidence pack. When the private product tool is available, the agent saves a **new private validation bundle** with a buyer/problem/offer brief, dated evidence and assumptions, a measurable no-spend validation plan, unit-economics assumptions, risks and the actual artifact. This is create-only for broad income goals: existing product revisions still require explicit user intent. Explicit job, freelance and paid-task searches remain on the paid-work path and are not forced into speculative product creation. The internal save does not publish or deploy, contact buyers or suppliers, accept commitments, purchase, spend or invest. A saved bundle is not automatically tested, validated by a buyer, deployed, sold or revenue.
- **Append-only buyer-validation evidence:** each agent-owned private product now has a Buyer evidence log in the Products workspace. The owner can record anonymised problem interviews, prototype demonstrations, pricing feedback, pilot interest/proposals and delivery feedback, with positive/neutral/negative/inconclusive outcomes, buyer segment/count, timestamp, evidence note and an optional public HTTPS reference. The API requires explicit owner confirmation, blocks unassigned products and rejects evidence URLs containing credentials, query tokens/fragments or private/local hosts. Evidence records are append-only and owner-attested; their counts are observations, not unique verified buyers or a product-market-fit score. This log does not alter paid-work application/acceptance, invoices, the income ledger or received-cash status, and does not contact anyone or create external commitments.
- **Agent-readable buyer-validation feedback loop:** general-purpose agents now have the read-only tool get_workspace_product_validation_evidence for bounded, dated summaries of records belonging to that agent's own private product. It exposes positive, neutral, negative and inconclusive observations plus event-type counts, preserves evidence notes and references, and signals when older records remain outside the current page. The result explicitly labels records as owner-attested rather than independently verified, calls buyer counts overlapping mentions rather than unique people, and keeps signed commitments, paid customers, sales, approved payments and revenue unestablished. The tool is auditable and cannot access another agent's product or create any commercial side effect.
- **Accepted paid-pilot commercial bridge:** a private product can record an already accepted, owner-confirmed paid pilot with anonymised buyer segment, agreement reference, agreed scope, amount/currency, payment terms and delivery milestones. The API links it to the existing accepted income-workflow state so the ecosystem can start evidence-backed milestone delivery and proceed through existing invoice approval/issuance and trusted receipt reconciliation. Matching agreement references are idempotent and conflicting rewrites are rejected. This is an owner attestation, not an independently verified contract or received income; it sends no proposal, contacts no buyer, issues no invoice and never creates cash-ledger entries.
- **Agent-driven multi-channel go-to-market builder:** the built-in `build_product_go_to_market_pack` tool creates a versioned, private acquisition pack for an agent-owned product. It compares at least three selected routes from search/content, communities, marketplaces, partnerships, referrals, targeted sales, paid acquisition, integrations, and launch platforms. Each route includes a fit hypothesis, actionable experiment steps, required assets, metrics, and channel-specific guardrails. The builder also writes draft landing-page copy, marketplace listing copy, partner brief, individually tailored sales-preparation material, a structured experiment plan, and a measurement template. It incorporates the product's owner-attested validation record counts without treating them as independently verified demand. Every plan is stored in a distinct `go-to-market/plans/<plan-id>/` folder so prior versions are preserved. This is internal preparation only: it does not publish, deploy, send messages, contact buyers, start campaigns, spend money, accept commitments, or verify sales or revenue.
- **Evidence-led acquisition performance loop:** private products now store append-only, idempotent cumulative channel snapshots across the nine go-to-market routes. Agents can read latest-per-channel funnel rates and comparable same-currency cost per qualified lead, or record new observations only when the task explicitly confirms the supplied labelled figures. Unreported measurements remain unknown, not zero; plan/product ownership and anonymised evidence-note checks are enforced. Spend and reported sales remain owner-attested and do not prove cash received; only the reconciled income ledger can establish verified receipts. The tools do not contact prospects, publish, launch campaigns, spend, invoice or move money.
- **Anonymised prospect-to-pilot conversion pipeline:** agents can record append-only, owner-confirmed prospect stages (identified, qualified, demo completed, proposal prepared/sent, or lost) using opaque references inside their own private product and saved go-to-market plan. Paid-pilot acceptance is not a free-form stage: it is appended only when the existing owner-confirmed accepted-pilot workflow links the prospect to the exact pilot and its income-delivery record. A read-only funnel report shows latest progression by channel, linked contract and invoice values separately, and cash only from current signature-verified received entries in the trusted income ledger. It blocks personal contact details in prospect identifiers/notes, prevents stage rewrites/backdating, and does not send proposals, contact buyers, create commitments, or claim revenue from a contract.
- **Channel-attributed acquisition economics:** the private prospect pipeline joins each channel's latest cumulative spend snapshot to prospect progression, accepted paid-pilot contract value, issued invoice value, and current signature-verified cash receipts attributed through the trusted income ledger. Spend remains owner-attested; contract, invoice and cash are separate by currency. Only the latest cumulative spend snapshot is used, and the source channel must match the terminal accepted-pilot event. Measurement periods may not align, so the comparison is explicitly not profit or ROI. Draft and approved invoice totals are excluded from invoiced value, and invoice totals use the invoice's own currency.
- **Structured business-model evaluator:** the built-in `evaluate_business_models` tool compares 2–8 materially different models using source/evidence status, buyer validation, channel maturity, delivery feasibility, contribution margin, break-even, repeatability, scalability, downside, startup cash and time to first cash. It returns transparent score components and weights; incomplete models remain unscored, explicitly blocked options are not assessed, and legally unclear models are held outside the validation ranking. Cash/time components are relative only within the submitted comparison. The readiness score is a prioritization heuristic, not a probability, forecast, recommendation or authorization to act.
- **Commercial operations:** income opportunities are evidence-checked and qualified before owner-approved submission/delivery steps. Invoices and signed payout events feed an idempotent ledger that distinguishes pending, failed, reversed, and currently received funds. A signed reversal changes the transaction's current ledger state without erasing the original signed receipt or reversal event, removes the reversed amount from current received totals, and recalculates any linked invoice balance/paid state; late credit notifications cannot silently restore a reversed transaction ID. A durable provider-transaction guard serializes concurrent webhook events even when no ledger event exists yet, so a first credit and first reversal cannot race past an empty-row lock. A replacement payout must use a new provider transaction ID. A forecast or invoice is not treated as cash received.
- **Standardized income-source intake:** the normal agent research path passes already-retrieved public-search evidence through the shared bounded `IncomeSourceAdapter` contract. Source calls are concurrency- and timeout-bounded, malformed responses are counted, adapter errors are redacted, and undisclosed payout or eligibility fields remain unknown. Each scan records per-source successes, failures, unique candidates, duplicates, rejected records and explicitly expired listings. Valid elapsed expiry metadata marks only open lifecycle states as expired; ambiguous dates remain unknown, and accepted work is never regressed. A normalized, indexed UTC deadline is backfilled by migration and the durable scheduler periodically expires due open leads even when a listing is not rediscovered. The agent receives source and expiry diagnostics in its research notes. This is evidence discovery, not automatic application or proof of revenue.
  The same canonical source identity is applied in the live research loop before evidence reaches the adapter or model context, preventing tracking-variant duplicates while preserving case-sensitive paths, meaningful query parameters, and the original evidence URL; private or invalid URLs are discarded before intake. Partial refreshes preserve previously observed evidence, deadlines and payment/eligibility details when later source results omit them.
- **Secondary live income source:** explicit job/employment searches also query Remote OK's free public JSON feed through a read-only HTTPS GET. The adapter checks the feed's attribution notice before processing, stores the source as Remote OK, and preserves each original job-post URL for a followed source link in the Income workspace. It does not use the Remote OK logo, follow application links, apply, or contact employers. Listing location is not treated as applicant eligibility; salary, currency, working hours and expiry remain unknown unless independently disclosed in validated source fields. The source runs through the same bounded, failure-isolated adapter pipeline alongside retrieved Tavily evidence. See [Remote OK's feed and attribution terms](https://remoteok.com/faq).

- **Additional public job source:** explicit job/employment searches also query Arbeitnow's unauthenticated JSON job-board API. The adapter scans up to three API pages (up to 900 source records), stopping early when enough matching jobs are found or the source reports no next page. Each next-page URL is validated against the fixed HTTPS API origin and expected page sequence; off-origin or malformed links are never followed. It locally matches relevant query terms and filters out non-remote listings when the request explicitly requires remote work. It keeps the original Arbeitnow listing URL and source name, applies per-page response-size and timeout limits, and strips HTML from bounded evidence. The feed does not provide verified applicant eligibility, compensation, payout currency, workload, or expiry for every listing; these remain unknown unless separately evidenced. The integration is discovery-only and never applies or contacts an employer. See [Arbeitnow's API documentation](https://www.arbeitnow.com/blog/job-board-api) and [API terms](https://www.arbeitnow.com/terms).
  The default recurring Income Scout now explicitly requests international remote job openings, so its daily scans include both built-in job feeds alongside retrieved public-search evidence. The first scan is attached to the schedule's durable workflow session; later scheduled scans continue the same session context. Only the exact previous default scout prompt is upgraded—customized scout queries are not overwritten.
- **Income opportunity triage:** `GET /api/v1/income-opportunities` supports category, payout currency, disclosed-economics, minimum-payout, and evidence-text filters, with deterministic sorting and bounded pagination. The Income page exposes these filters and loads additional 100-lead pages; unknown payouts sort last. The queue remains separate from application and received-income states.
- **Operational kernel diagnostics:** `GET /api/v1/readiness` reports database/schema state, enabled-agent and model-provider counts, integrations, repository inventory, workflow settings, and separate broad-web and direct-job-search readiness. The Tavily check describes general public-web research only. The `job_search` check lists the built-in unauthenticated Remote OK and Arbeitnow feeds, requires an explicit job-search intent and a runnable agent, and remains independently available when Tavily is not configured. It reports adapter inventory and scan prerequisites, not network reachability: live connectivity, source availability, and actual scan success remain `not_tested`. The endpoint never returns credentials or source URLs and makes no provider/feed request. Generic agent execution readiness is not presented as proof that all income-discovery routes are available.

### Platform strategy

The project reuses established components where they fit: **LiteLLM** provides multi-provider model access; **MCP and OpenAPI** provide the connected-tool ecosystem; **FastAPI**, **Next.js**, **PostgreSQL**, **Alembic**, and **Docker Compose** provide the application and deployment foundation. The durable workflow control plane remains project-specific because it owns the agent/repository model, workflow governance, checkpoints, budgets, and income ledger.

LangGraph, Dify, n8n, and hosted agent platforms are candidates for targeted integration—not dependencies claimed to be live today. Any adoption should replace a concrete subsystem only after parity checks for persistence, supervised approval, per-agent permissions, tenant isolation, and the applicable commercial license. Avoid running duplicate orchestration engines without a clear benefit.

### What is still required before production

- Configure real model-provider credentials or a reachable local Ollama endpoint, OAuth applications, and the integrations each workflow needs.
- Set production secrets, TLS/reverse-proxy policy, exact CORS origins, backups, monitoring, retention, and restore procedures.
- Validate real provider/tool calls, human approval/revision cycles, concurrency and recovery under load, and the payment provider's signed webhook contract in a controlled environment.
- Verify commercial platform terms, deployment capacity, abuse controls, support, and cost limits before offering multi-tenant or customer-facing service.

A green readiness `status` means the database is reachable and migrations match the checked-out application. `execution_ready` additionally requires at least one enabled agent whose selected model prefix matches an enabled, configured language-model provider, and decryptable credentials for every enabled provider record preloaded by the normal workflow runtime (agent model prefixes plus the shared OpenAI, fal.ai, Resend, and GitHub adapters). The `job_search` readiness check is intentionally separate from Tavily-backed broad public-web research: the built-in Remote OK and Arbeitnow feed adapters require no API key, but are only called for explicit job/employment search intent. `scan_ready` means the local application, schema, runnable agent and source adapter definitions are configured; live provider/feed connectivity is not tested by readiness. A non-Ollama model provider needs a successfully decrypted, non-empty key. Ollama needs a non-empty API base URL and may omit its API key; when a key is saved, it must still be decryptable because the runtime loads it. Any unreadable stored provider credential in the runtime's preload set makes `execution_ready` false. This checks Fernet decryption and stored configuration only; it does not verify that a provider accepts the key, that a service is reachable, or that inference succeeds. Partial agent/provider coverage is reported as a warning. The readiness endpoint is protected by the normal application API-key middleware when `APP_API_KEY` is set.

## Start the stack

Requirements: Docker Engine with the Compose plugin, and a machine with enough memory for PostgreSQL, the API, the frontend, and optional browser/sandbox workers.

```bash
cp .env.example .env
```

Before starting, set fresh values in `.env`:

- `POSTGRES_PASSWORD`: a strong database password.
- `APP_API_KEY`: an application access key (at least 32 characters in production).
- `ENCRYPTION_KEY`: a Fernet key used to encrypt saved integration credentials. Generate one with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Generate an application key with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Keep both keys backed up securely: losing the encryption key prevents decryption of credentials already stored in the database.

Start the application:

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

Open the workspace at [http://localhost:8080](http://localhost:8080). The frontend is exposed on port 8080; the API and database are internal Compose services.

Check service and kernel readiness:

```bash
curl -fsS http://localhost:8080/api/v1/health
# When APP_API_KEY is configured:
curl -i -H "Authorization: Bearer $APP_API_KEY" http://localhost:8080/api/v1/readiness
```

The health route is public. The readiness route uses the normal API-key middleware; omit the authorization header only when no application key is configured.

For an explicit live model check, run one tool-free request against a selected enabled agent from the backend service:

```bash
docker compose exec backend python -m app.provider_preflight --agent-id YOUR_AGENT_ID
```

This optional preflight sends one small model request (up to 32 output tokens), may incur the provider's normal usage charge, and reports only status metadata. It does not run tools, change agent/workflow data, or test every provider. Without `--agent-id`, it chooses the first enabled agent with an enabled matching provider. A successful result verifies only that one agent's selected model can complete a request; it does not establish full production readiness.

## Tool-free agent task-path preflight

Exercise one enabled agent through the mandatory planning, text-generation, and independent verification stages:

```bash
docker compose exec backend python -m app.agent_task_preflight --agent-id YOUR_AGENT_ID
```

A custom text task can be supplied with `--task "Your task here"`. The default task requests a five-step checklist. The diagnostic calls the configured model for planning, deliverable generation, and verification; kernel-side acceptance-criteria coverage is enforced before it reports success. A kernel-generated fallback plan or an incomplete/unavailable verifier produces a partial result rather than a pass.

This diagnostic intentionally exposes no tools, browser, integrations, filesystem, or external-action capability. It does not create workflow runs, change agent/provider records, or persist task output. It can make multiple real model requests and may incur normal provider usage charges. A pass validates the text-only task path for that agent; it does not validate connected-tool execution, file/media creation, multi-agent handoffs, supervised review, payout workflows, or production deployment.

The JSON report includes per-stage and total latency. When a stage raises an exception, it reports the affected stage and safe exception class name without exposing raw provider error details. Invalid planner output is distinguished from a provider exception; execution failure marks verification as `not_run`, and an unavailable verifier cannot be treated as success.

## All-agent readiness checks

Run the text-only task path across enabled agents in stable, sequential batches:

```bash
docker compose exec backend python -m app.agent_task_preflight --all-agents --max-agents 10
```

Each selected agent goes through the same plan, text-generation, and independent verification stages used by the task-path diagnostic. This uses real model requests and may incur provider charges. The command exposes no tools or external-action capabilities and does not create workflow runs or modify agent records. A full batch is reported as passed only when every enabled agent was included and every agent passed. For a larger population, use the returned `next_offset` to continue:

```bash
docker compose exec backend python -m app.agent_task_preflight --all-agents --max-agents 10 --offset 10
```

An individual agent can still be tested with `--agent-id YOUR_AGENT_ID`. Batch failures are recorded against the affected agent without exposing raw exception text; the remaining agents continue through the batch.

## Read-only tool-dispatch checks

Exercise the orchestrator's bounded tool-dispatch path for one agent:

```bash
docker compose exec backend python -m app.agent_tool_preflight --agent-id YOUR_AGENT_ID
```

Or check enabled agents in batches of up to three:

```bash
docker compose exec backend python -m app.agent_tool_preflight --all-agents
```

This diagnostic permits exactly one built-in, agent-private, read-only operation (`list_workspace_products`). It verifies the dispatcher, recorded tool action, and independent verification, but does not test every connected integration or any write operation. The orchestrator records a normal run and tool-action audit entry; it does not mutate workspace products or call external services. By default the kernel chooses the single permitted tool route. Add `--model-tool-selection` only when you also want to test whether the model selects that allowed function; this makes an additional provider request and may incur usage charges. Batches run sequentially, are capped at three agents per invocation, and expose `next_offset` for continuation.

These checks complement rather than replace live integration-specific validation, supervised workflow review, multi-agent handoffs, deployment security, load testing, and payout reconciliation. A passing preflight is not a production-readiness or revenue claim.

## First-use setup

1. Open **Tools** and configure at least one language-model provider, or enable the optional local Ollama profile.
2. Create one or more general-purpose agents. An agent's name or task context may guide emphasis but must not narrow its supported task scope.
3. Connect tools and grant only the operations each agent should use. A discovered integration is not automatically authorized for every agent.
4. Add workflow connections. A source agent receives its run query; downstream agents receive handoffs from their connected upstream agents.
5. Choose the workflow mode. Unsupervised is the configured default; supervised mode adds an independent review stage and a user approval/revision gate.
6. Use agent-private and shared repositories to provide persistent knowledge. Private memory and repositories remain separate from shared workflow context.

## Local API runtime smoke tests

To verify a saved Python or Node API, add a JSON manifest to the same private product as the application entrypoint. Example:

```json
{
  "runtime": "python",
  "entrypoint": "app.py",
  "openapi_document": "openapi.json",
  "startup_timeout_seconds": 10,
  "cases": [
    {
      "name": "health endpoint",
      "method": "GET",
      "path": "/health",
      "expected_status": 200,
      "expected_json": {"ok": true},
      "expected_json_subset": true,
      "expected_headers": {"Content-Type": "application/json"}
    },
    {
      "name": "create item",
      "method": "POST",
      "path": "/items",
      "json": {"name": "Widget"},
      "expected_status": 201,
      "expected_text_contains": "created"
    }
  ]
}
```

The optional openapi_document field links the manifest to a saved OpenAPI 3.0/3.1/3.2 document; every test case must match a documented path, method, and expected response code before the server starts. When an operation declares body schemas, the runner also validates request and actual response bodies against the matching media-type schema, including local component references. OpenAPI 3.0 nullable semantics and the OpenAPI 3.1/3.2 JSON Schema 2020-12 dialect are supported. External schema references and identifiers are rejected, never fetched; validation findings are reported per case while remaining cases continue. The agent can run this manifest with the run_workspace_product_check tool using action api_smoke_test and the manifest's relative path (for example, api-tests.json). The runner starts the application with HOST=127.0.0.1 and a temporary PORT, executes cases against loopback only, and terminates the process group afterward. The application must use dependencies already available in the isolated image; the checker never installs packages or calls external services.
## Optional local model runtime

The local Ollama service is an optional Compose profile:

```bash
docker compose --profile local-ai up --build -d
```

Pull a model into the Ollama service and configure the corresponding `ollama/<model>` provider/model in the workspace. GPU acceleration is host-dependent and is not configured automatically by this Compose file.

## Operations and deployment

- Backend migrations run before Uvicorn starts in the backend container.
- PostgreSQL data, browser jobs, sandbox jobs, and optional Ollama models use named Compose volumes.
- The sandbox has no network access. Browser egress is routed through the browser proxy; the browser worker is isolated on a private network.
- For production, set `APP_ENV=production`, configure HTTPS and an external reverse proxy, restrict `CORS_ORIGINS` to exact trusted origins, use managed secrets, back up PostgreSQL and the encryption key, and monitor both health endpoints and container logs.
- The authoritative requirements are in [the owner directive](docs/direct-instructions-from-the-owner.md).

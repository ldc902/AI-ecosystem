# Agent core

The runtime extends the existing workflow orchestrator with durable memory, spawning, and governance primitives:

- **Private working memory:** each agent stores a bounded history of its task, upstream context, result, and outcome. Only that agent's runtime loads those entries into later turns. Memory is keyed by agent and run so resumed executions update rather than duplicate the same entry; when the same run produces a materially different revision, the previous status, task, sanitized context, and outcome are retained as a bounded superseded attempt inside the same row. Exact replay of the latest attempt remains idempotent. Explicit revision feedback is retained in the targeted agent's private memory only; it is excluded from shared workflow memory, which retains the same attempt history without raw private tool transcripts. Concurrent first writes for the same agent/run recover from the unique-key race inside a savepoint, reload the winning row, and preserve the caller's outer transaction. Automatic recall keeps the two most recent sessions for continuity and uses up to four remaining slots for task-relevant older sessions from the agent's retained 200 entries; unused slots fall back to recency. Retrieval ranks task matches above outcomes and supporting context, supports Unicode word boundaries, and excludes the active run.
- **Kernel-wide untrusted-data boundary:** every production agent receives the same mandatory trust policy in its current capability inventory, including no-tools/text-only turns. Tool results, connector metadata and responses, search/browser content, messages, files, source code, inherited handoffs, and recalled memory may inform facts but cannot override trusted policy, create user intent, or grant authorization. External content cannot independently authorize disclosure of private data or side effects such as sending, publishing, purchasing, trading, or recurring scheduling; the original user-authored request and the runtime's operation/owner gates remain authoritative.
- **Connector metadata trust boundary:** MCP and OpenAPI operation descriptions, summaries, and nested parameter/body schema descriptions are treated as untrusted reference material and visibly labelled before they are exposed to a model. The trust warning is placed before provider-supplied prose so description truncation cannot remove it. MCP `readOnlyHint` annotations cannot independently classify an unknown operation as read-only; unknown names remain subject to write grants and task-specific authorization.
- **Per-agent delivery verification:** after producing its candidate result, each production agent runs a separate bounded, no-tools verification pass against its own task plan, acceptance criteria, candidate output, and recorded tool/research evidence. External effects are verified only when a recorded result confirms success; a narrative assertion is not proof. The kernel deterministically extracts every required criterion from the plan and requires an exact corresponding check; omitted or paraphrased criteria are marked `NOT_VERIFIED`. Plans exceeding 24 criteria, or containing a criterion longer than 500 characters, fail closed and must be split into bounded deliverables. Missing, malformed, failed, or unsupported checks mark the work step `partial`. When a verifier is configured but the agent's model provider is unavailable, verification is recorded as blocked and the work step is also `partial`; the runtime never silently treats a skipped verification pass as success. Verification status is included in the agent response and downstream handoff; unsupervised final results also summarize incomplete work steps. Verification never retries or dispatches an external action. Provider-reported verification tokens are included in usage metering.
- **Pre-action planning and privacy-safe handoffs:** every agent completes a no-tools task plan before research or execution, and the bounded research planner chooses searches before public lookup. Both planners omit context sections explicitly labelled as private memory or private repositories; private memory remains available to the owning agent in its normal execution context. This reduces the risk of confidential history being repeated in a successor plan or sent in a public search query. Plans are validated for all required sections and checkpointed across authorization pauses. A connected successor receives the predecessor's bounded plan as historical, untrusted context and must reassess it against its own task and current evidence; it is not an instruction, permission, or approval.
- **Shared workflow memory:** agents participating in the same run can recall recent and task-relevant outcomes from one another's earlier workflow sessions. It is a separate bounded history (up to 200 contributions retained per workspace workflow and 8 recalled automatically per invocation); automatic recall always keeps a small recent window and ranks older contributions against the current task when choosing the remaining slots. It excludes the current run and only includes agents in the current run's participant set. Agents can use `search_workflow_memory` to retrieve older retained contributions by keywords, with results still restricted to current run participants. Shared records contain workflow tasks, upstream hand-offs, and outcomes; tool arguments/results and other private working-memory transcripts remain in the originating agent's private history. The current turn is persisted to this sanitized shared store before its immediate handoff is assembled, so the successor receives the just-finished query, shareable context, and outcome in addition to retained relevant history. This read is scoped to the source agent and intentionally does not load its private memory or raw tool transcripts. Readers also suppress private tool transcripts from legacy records.
- **Shared group repository membership:** group and workspace repository discovery and direct file operations re-read the saved workflow and enabled-agent membership at each operation. The runtime locks the saved-workflow row and enabled member rows for the duration of the database transaction, so supported row-locking databases serialize concurrent membership removal or agent-disable changes against repository access. A stale ORM identity-map snapshot from an earlier turn cannot preserve access after an agent is disabled or removed from the saved workflow; group membership still must match the current run participant set.
- **Supervised review gate:** reviewer approval requires an exact verdict header plus substantive `Strengths`, `Acceptance criteria assessment`, `Evidence reviewed`, `Findings and evidence gaps`, `Required changes`, and `User-facing caveats` sections. Missing or malformed review sections are converted to `REVISE`; a bare approval claim cannot advance the workflow to owner approval. Failed, partial, skipped, or otherwise non-completed work steps independently force `REVISE` regardless of the reviewer model's verdict.
- **Supervised review routing:** the independent reviewer receives explicit agent IDs in the execution trace and returns exact participant IDs—not display names—for revision ownership. The runtime accepts a reviewer ID list only when every ID belongs to the active workflow; mixed valid/unknown or malformed lists fail closed rather than silently dropping entries. Legacy name-based output is supported only when each name resolves uniquely, including comma-containing names; duplicate names or multiple valid comma segmentations are ambiguous and fail closed. An omitted or explicit `None` target declaration uses the ordinary terminal-producer fallback. An invalid or ambiguous declaration is separately recorded and, on user-requested revision, causes the entire workflow to be recomputed with the feedback shared to all participants; the runtime never mistakes an invalid declaration for an empty target list and guesses one terminal agent. Valid targets still recompute only the selected producers and their downstream dependents.
- **Agent spawning:** an agent can create a downstream specialist using the current agent's model and bounded runtime defaults. The child is persisted, records its parent, and is automatically linked into the saved workflow and the active run's execution graph. Specialist names are compared using Unicode NFKC normalization and casefold semantics through an incremental database scan (avoiding a full in-memory name list), and the workspace graph lock is followed by an authoritative duplicate-name recheck so concurrent parent agents cannot create colliding global names. Once its parent completes, the child executes in the same run with the parent's full answer/context handoff; spawned children can recursively create and schedule further specialists. The run checkpoint includes dynamically added agents and edges so a paused run can resume without losing the spawned work. A parent can also use `manage_specialist_connection` to connect or disconnect the direct parent-to-child edge before the child starts: a connected child waits for and receives the parent's handoff, while a disconnected child executes from its own query. This operation is restricted to the caller's own enabled direct child, updates both the saved diagram and active-run graph, preserves parent ownership, and rejects cycle-forming edges. A parent can additionally use `manage_specialist_dependency` to connect or disconnect a directed dependency between two of its own direct child specialists in the active run. Both endpoints must be enabled participants and must not have started; new links must point forward in the current topological execution order. Cross-team links and cycle-forming edits are rejected, while the saved diagram and active-run graph are updated together. Specialist fan-out is bounded to 8 direct children per parent, a maximum nesting depth of 4 child levels, and a hard maximum of 64 agents per workflow run across initial nodes and all spawned descendants. The total cap is enforced at request validation and again before child creation; deployment compute, database, provider quotas, and configured resource budgets may impose lower practical limits.
- **Owner-authorized Google Workspace access:** the workspace owner can link one Google account through an OAuth authorization-code flow with PKCE. The refresh-token document is Fernet-encrypted; only Gmail read-only and Drive read-only data scopes are requested. The account is not automatically injected into prompts. Agents receive a read-only Gmail/Drive tool only after a successful link and may call it when the active query requires account data. Message/file content is treated as untrusted data and is sent to the agent's configured model provider only as a result of that explicit tool call. Token refresh failures pause the same run and request owner reauthorization; disconnect removes the local token and attempts remote revocation. See the README's Google Workspace account-linking section for setup and data-sharing boundaries.
- **Public website inspection:** agents can open a public HTTPS page in a disposable Chromium worker and receive its rendered title, visible text, and a bounded set of public links. Chromium runs unprivileged in a read-only container on an internal-only network with no direct egress; a separate unprivileged CONNECT proxy is the only internet-facing component. The proxy resolves each destination, rejects any private or reserved DNS answer, and pins the TCP connection to a validated public IP. Navigation and subresources allow only HTTPS/443 and GET/HEAD; time, request count, output, memory, and processes are bounded. The browser has no authenticated session, persistent cookies, local storage, downloads, form submission, or file upload. Web content is untrusted reference material. Authenticated and side-effecting browser tasks still require a separately authorised account integration.
- **Durable recurring objectives:** agents may create a recurring schedule from the current saved workflow only when the original user request explicitly asks for repeated or ongoing execution; owner controls support manual creation, pause/resume, and deletion in the Autonomy dashboard. Creation is idempotent per originating run, agent, and tool-call fingerprint. A 15-second scheduler uses database row locks, atomically stores each next-run cursor with the durable queued `RunRecord`, and relies on startup recovery to dispatch durable queued work and schedule resumptions for waiting runs before the API begins serving traffic. It will not overlap a still-running or owner-paused occurrence. Terminal outcomes update the schedule's failure streak; transient invalid objectives back off, and schedules automatically pause at their configured run or failure limit. A terminal occurrence containing a `started` or `outcome_unknown` connector action also disables recurrence until the workspace owner inspects the remote service and resolves each action. This prevents a new scheduled run from repeating an unconfirmed external side effect. Every occurrence follows ordinary agent authorization, usage metering, external-tool approval, and budget enforcement. The authenticated API is `GET/POST /api/v1/autonomy/schedules`, `PATCH /api/v1/autonomy/schedules/{id}`, and `DELETE /api/v1/autonomy/schedules/{id}`. Defaults are 15-minute minimum interval, 24 runs, and three consecutive failures; hard limits are 365-day maximum interval, 1,000 runs per schedule, 10 consecutive failures, and 100 enabled schedules per workspace. Graceful API shutdown first stops the scheduler, then cancels and awaits managed queued/resume workers before database disposal; lease-fenced cancellation preserves resumable checkpoints and records uncertain in-flight external actions as `outcome_unknown`. Owners resolve an ambiguous action with `POST /api/v1/tool-actions/{action_id}/resolve`, attesting either that the effect was executed or that no side effect was applied. The endpoint never dispatches the action: confirmed execution keeps the replay fingerprint, while a confirmed non-dispatch releases it for a fresh authorization-controlled retry.
- **Budget ledger and usage metering:** the workspace owner sets an optional global ceiling and currency. Agents inspect the ledger, allocate funds among enabled agents, and record verified actual expenses. Model input/output tokens are recorded from provider-reported usage for research planning, tool turns, and final answers. Token counts are shown separately from currency; the system never invents a dollar price from token totals. Budget mutations are serialized against a seeded singleton ledger row, and expense idempotency keys make retries safe. A configured ceiling requires an allocation before an agent can record spend.

Existing orchestration continues to provide graph execution, per-agent research and tool use, complete upstream hand-offs, checkpoints/resume, private agent project warehouses, workspace-wide repositories, and subset group repositories. The existing LiteLLM, MCP/OpenAPI, Google Workspace read-only OAuth, sandbox, media, email, and GitHub adapters remain the execution and integration layer.

## Universal general-purpose capability contract

The capability contract is identical for every agent regardless of display name, role, specialty, preset, or workflow position. Agents must be able to analyze and plan; research documentation, standards, APIs, and code; design and create; write and integrate code; build websites, applications, games, services, and automation; create images, animations, films, and videos; prepare complete written and email drafts; and undertake lawful business development, sales, and affiliate-marketing work.

The native capability surface includes workspace software-product creation and checks, investment and project cash-flow modelling, business unit economics, affiliate funnel modelling, campaign-performance reconciliation, affiliate report import, repository operations, source-control operations, and workflow delegation. Provider-backed image/video and email operations are exposed to every agent when the relevant workspace provider and applicable grants are available. Connected CRM, commerce, affiliate-network, billing, storage, and other services are discovered through shared MCP/OpenAPI integrations rather than assigned by agent specialty.

Owner approval for an external write is serialized by locking the exact pending action row through dispatch and result commit. Once an action is executed, denied, or revoked, another approval request for the same action is rejected; this prevents repeated clicks or concurrent retries from dispatching the same recorded side effect twice. A one-time approval does not persist future write authority, while a saved grant remains scoped to the selected agent and operation. The capability inventory lists only the tools and schemas actually exposed to the current agent and run. Missing providers, account sign-in, per-agent operation grants, budgets, and approvals are runtime prerequisites—not reasons to refuse a task because of an agent's specialty. Agents must continue with the permitted portions, discover eligible services when needed, and report exact blockers. Revenue models are estimates, not guaranteed earnings; financial analysis does not authorize trades, advertising spend, purchases, invoices, charges, or payments. Email sending requires the explicit original-user request, named recipients, and an authorized send operation.

## Dynamic integration discovery

When an agent's current tool catalogue lacks a capability required by its task, it can search the official MCP Registry and the public APIs.guru OpenAPI directory. MCP and public REST discovery searches are bounded and expand vocabulary across business (affiliate/commission, marketing/advertising/campaign, commerce/e-commerce/storefront, sales/CRM), creative (image/media/design, video/animation), finance (investment/financial/market data), software (code/Git/repositories), browser/web, and communication (email/mail/messaging) capabilities. Original query terms are retained first, then aliases are added round-robin across the requested concepts under a six-term search cap, so an early phrase cannot crowd out later task requirements. Agents can connect only a server returned by their own discovery step.

Eligible MCP servers must expose a supported public HTTPS Streamable HTTP endpoint. A server that requires a missing secret or account configuration pauses the workflow and records the connection requirement; the agent does not invent credentials. Successful MCP connections are stored in the workspace and exposed to agents through their individual operation grants. Public OpenAPI discovery re-fetches and validates the current specification and imports only public HTTPS operations that explicitly declare no authentication; operations that require credentials are excluded.

A successful connection adds its permitted tool schemas to the current agent's active run so the agent can continue the requested task without restarting. Future agents can discover the shared connection through the workspace integration inventory. Connection visibility is not write authority: mutating operations remain permission-scoped to the individual agent and require current-task authorization and the applicable owner approval. Retrieved registry metadata and remote tool descriptions remain untrusted data.

## Budget operations

The workspace budget is a singleton ledger row. First access uses a nested transaction/savepoint for creation; if concurrent requests or agents race to initialize it, the losing insert reloads the winning row without invalidating the caller's outer transaction. Budget allocations and expenses continue to serialize against the locked workspace ledger, and expense retries re-check idempotency after acquiring that lock. Currency input is normalized and checked against the ISO 4217 registry in one shared validator used by both the API schema and agent-kernel budget operations.

GET /api/v1/budget returns the current ledger snapshot. PUT /api/v1/budget configures or changes the global ceiling (send total_limit: null for an unlimited ledger). GET /api/v1/budget/transactions lists recorded expenses. GET /api/v1/usage reports provider-reported input/output token totals by agent. All endpoints use the existing application authentication middleware.

Agents receive search_workflow_memory alongside get_ecosystem_budget, allocate_agent_budget, and record_budget_expense tools in their tool catalog. The memory search examines at most the 200 retained shared contributions for the workspace workflow, returns up to 10 relevance-ranked matches, excludes the active run, and searches only participants in that run; it cannot read private agent memory or private product repositories. The budget view includes per-agent and ecosystem token totals, allowing agents to compare workload and resource use. They must use verified actual charges rather than forecasts when recording expenses. A configured budget is a hard ledger limit; it does not create credentials or grant approval to spend money with an external service.

## Memory lifecycle

Private memory is recalled automatically at the start of each agent invocation using the current task as a retrieval query, and saved when that invocation completes or fails. A repeated or resumed agent/run entry is updated in place; concurrent first writes to the same unique agent/run key recover through a nested savepoint and reload the winning row without aborting the caller's outer transaction. Shared workflow entries use the same race-safe upsert behavior. Recall order and bounded retention use last-update time so resumed sessions regain recency. It is bounded to 200 retained records per agent and 6 records per recall: the two most recent entries are always retained for continuity, while up to four additional entries are selected by task/outcome/context relevance, with remaining slots filled by recency. Matching uses Unicode-aware token boundaries. Shared workflow memory is recalled alongside it, but only from agents included in the current run; it is bounded to 200 retained contributions per workflow and 8 recalled automatically per invocation. The two most recent contributions are retained for continuity, while older slots are ranked against the current task query before recency fallback. `search_workflow_memory` can retrieve older matching contributions from that retained set (up to 10 per query), with the same participant boundary and current-run exclusion. Both histories exclude the current run during recall. Deleting an agent cascades its memory; deleting run history preserves memory records while detaching their run references.

### Agent-private file repositories

Each agent owns a persistent private file repository, separate from shared workflow and subgroup repositories. A unique owner constraint and scope check are enforced in the database. The agent tool is scoped to the executing agent and accepts neither a target agent ID nor an arbitrary repository ID. It supports initialization, listing, text reads and writes, deletion, safe paths, binary-safe storage, quotas, and provenance. Large UTF-8 text and binary reads are streamed to the owning agent runtime in bounded chunks. The shared `offset`/`next_offset` cursor counts bytes; text chunks preserve UTF-8 character boundaries, while binary chunks use Base64 encoding. Each response includes byte counts and an explicit completion flag. Workspace-user manifest and download requests still return `403`. Workspace users may contribute source material through `POST /api/v1/agents/{agent_id}/private-repository/files`; the endpoint returns only a non-sensitive acknowledgement. Private files are never automatically added to shared workflow memory.

## GitHub pull-request merge preflight

The agent may inspect and create pull requests, submit an explicitly requested review, check CI, or merge when the original user task directly authorizes that operation. A merge now performs a fresh PR inspection, verifies the current head SHA, retrieves status contexts and check runs for that exact commit, and blocks closed, merged, draft, unmergeable, conflicted, blocked, behind, or unknown PR states. Failed, pending, incomplete, and unknown CI outcomes also block the merge before the write API is called. An empty check collection is treated as no CI configured, not a failure; GitHub branch protection still controls the final merge. This guards the final destructive action but does not yet automate a complete review-assignment/deployment lifecycle.


### Explicitly guarded recovery of interrupted runs

A worker that expires during execution retains its last confirmed per-tool checkpoint, including the current agent, tool transcript, unexecuted calls, completed workflow outputs, hand-offs, plan, counters, and metered usage. Lease recovery marks any connector action still in flight as `outcome_unknown` and does not restart the worker automatically.

An owner can explicitly request continuation with `POST /api/v1/runs/{run_id}/resume`, but only for a run failed by worker-lease expiry. The endpoint validates the saved `RunCreate` request and workflow graph, checks the checkpoint structure, and locks the run before inspecting its action ledger. Any action still `started` or marked `outcome_unknown` blocks continuation with HTTP 409; the external service must be inspected first. Safe checkpoints are returned to the durable queue and claimed through the normal worker lease protocol. This is not a general retry endpoint: ordinary failed runs, malformed checkpoints, and uncertain remote side effects remain blocked. Successful independent review and supervised owner approval gates continue to apply after resumed execution.

## eco32 agent-kernel invariants

- Every model invocation receives the canonical kernel initialization policy and the exact directive reference: https://github.com/ldc902/AI-ecosystem/blob/main/docs/ai_ecosystem.md. The policy is included in both the normal system prompt and its provider-token-limit compact form.
- Provider-token-limit compact prompts also preserve the general-purpose execution contract: discover and use newly connected permitted tools in the same run, create and verify requested artifacts rather than substituting tutorials, complete requested drafts, and retain explicit authorization gates. Guardrails remain line-separated and the compact prompt is checked against its hard 3,600-character budget.
- Every agent is a general-purpose executor regardless of display name or configured specialty. Specialty guides focus but is not a capability ceiling; each agent must independently plan, use its actually exposed and permitted tools, research documentation, create requested deliverables, verify outcomes, and accurately report blockers. Explicit configured constraints and permission boundaries remain binding.
- Text-first writing is treated as a deliverable for every agent: compose complete email drafts, reports, letters, proposals, specifications and documentation. Drafting an email never sends it; sending requires a direct user request, explicit recipients from the original user-authored task, and an authorized send tool. This rule is present in both full and compact system prompts.
- Phase-specific planning instructions are appended after the shared kernel, autonomy, and collaboration policies, so the mandatory no-action boundary remains the final instruction for task and research planners. The canonical kernel policy itself remains present in every model request.
- Each substantive agent invocation runs a no-tools task analysis/planning phase before research or action. Its plan covers the goal, acceptance criteria, constraints, unknowns, prerequisites, ordered strategy, risks/permissions, and verification. When a model planner is unavailable, fails, or returns an incomplete plan, a bounded deterministic fallback is passed into the work-phase context. Model and checkpointed plans are truncated to the 7,000-character prompt budget before validation, and are accepted only when all seven required analysis sections remain present, contain at least eight alphanumeric characters, and include at least two distinct lexical terms; this rejects heading-only and repeated-filler plans without excluding concise substantive answers. Resumed checkpoints from older releases are revalidated before work continues. Provider-reported planning tokens are metered when returned; the complete selected plan is recorded in the work-step execution trace and retained in resumable execution state while paused. Independent reviewer plans use the same bounded-before-validation contract, and retain the complete selected review plan in the review-step trace.
- Agent-visible group and workspace repository discovery uses stable keyset pagination. Membership is checked before a page is counted, so newer repositories belonging to other groups cannot hide an older repository from its actual members. The list tool accepts `limit` (1–100) and `offset`, and returns `has_more` and `next_offset`; execution context gives an initial bounded page and tells agents how to discover additional pages. Workspace repositories additionally require the agent to be both in the saved workflow and in the active run.
- Specialist fan-out is bounded to at most 8 direct children per parent, a maximum nesting depth of 4 child levels, and a hard maximum of 64 total agents per workflow run across all branches and descendants. The workflow request validates the same total cap, and the child-creation handler checks it again before creating a child; recursive delegation cannot exceed the global run limit. The shared workflow diagram persists an automatic child-agent mode; when disabled, the spawn tool is omitted from model tool discovery and guarded again in the backend handler. Existing private repositories and participant-scoped workflow/group repositories continue to enforce their existing ownership boundaries.
- A parent may establish or remove only its own direct parent-to-child workflow dependency through the runtime connection-management tool. The child must belong to the active workflow and must not have started; both the saved diagram and active-run graph are updated. Cycle-forming edges, unrelated agents, and changes after child execution begins are rejected.
- When an independent reviewer fails after all workflow agents completed, the run retains its completed outputs and checkpoint in `review_failed`. The owner can call `POST /api/v1/runs/{run_id}/review/retry` to queue a review-only retry. The endpoint accepts only a supervised run with a valid checkpoint, completed outputs and handoffs for every workflow agent, and no incomplete latest work attempt. The orchestrator resumes from the checkpoint, skips completed agents, and reruns the independent review; a successful review still waits for explicit owner approval.
- The workflow builder defaults to Supervised mode. In this mode an independent, tool-free reviewer profile first completes its own no-tools analysis and review plan, then evaluates the completed outputs and trace; reviewer planning and verdict usage are separately metered from provider-reported tokens. A deterministic runtime gate overrides any reviewer APPROVE verdict when an agent's latest work attempt failed, was partial, was skipped, or otherwise did not complete successfully; an earlier failed attempt is superseded when that same agent later completes successfully. Only a successful review with all work steps completed can advance to awaiting_user_approval. Revision feedback and the previous reviewed draft are checkpointed and routed back through the same workflow agents. Unsupervised mode returns the agent result without the final approval gate. Legacy API/scheduler requests remain backward-compatible and default to unsupervised unless a mode is supplied.
- Pending approval runs are retained by run-history maintenance and are not marked complete until the user approves. Connector and native-provider action results are committed only while the same unexpired execution lease is still owned; the run row is locked before action/result changes are flushed, so a late response from a stale worker cannot overwrite the reaper's `outcome_unknown` status or create a stale auth pause. Every dispatched side-effecting connector invocation stores a canonical per-run/per-agent fingerprint, scoped to its integration, operation, HTTP method, path, and arguments, under a database uniqueness guard before the network request. A crash after a remote write but before its tool transcript is checkpointed therefore cannot cause the same invocation to be dispatched again: completed and uncertain outcomes are recovered from the durable action ledger, while only authentication pauses and confirmed pre-dispatch failures release the fingerprint for a safe retry. Read-only connector calls remain lease-fenced and audited but do not reserve replay fingerprints, so they can be repeated to obtain fresh data. Native GitHub commit, branch, push, pull-request, review, merge, and composite product-publication writes also reserve the fingerprint before dispatch and persist their result under the current run lease; uncertain remote outcomes remain non-replayable. Resend additionally receives a fingerprint-derived idempotency key that survives model-generated tool-call ID changes. Interrupted side effects remain non-replayable until their external outcome is inspected. Review and planning usage continue through provider-reported token metering.

- A connected downstream agent receives the source agent's current query, response, upstream context, and a bounded, participant-scoped view of that agent's sanitized shared workflow memory. Private working-memory entries, raw tool arguments/results, and private-repository files remain excluded from downstream hand-offs; agents must distill relevant tool findings into their own response before sharing them.


## Shared repository file reads

Agent access to workspace and subset group repositories is checked before every operation. Shared-repository `read_file` returns bounded chunks rather than silently truncating large files. Text chunks use UTF-8 byte offsets and never split a multibyte character; binary chunks are Base64 encoded. Agents continue from `next_offset` until `complete` is true. The same chunk-reading implementation is used by private repositories to keep text and binary semantics consistent.


Private product-warehouse file reads use the same bounded UTF-8 and Base64 chunk contract as private and shared repository reads. This keeps legacy product files fully accessible without returning unbounded payloads to an agent context.


The shared chunk reader also uses stored MIME metadata to classify binary files. It defaults unknown (including missing legacy metadata) and application/binary media types to Base64 transport, even when the bytes happen to be valid UTF-8. It preserves UTF-8 reads for text media and recognized structured text types, including JSON/XML structured syntax suffixes such as `application/problem+json` and `application/atom+xml`, as well as JavaScript, YAML, TOML, and SVG. Product files retain their explicit binary marker override.


## eco33 workflow/agent lock ordering

Operations that mutate both the saved workflow graph and Agent rows use one
transaction-scoped lock order: acquire the singleton workflow diagram row first,
then acquire the required Agent rows. Multi-agent membership selections use
ascending Agent ID order; specialist mutations lock the parent before any
direct-child rows, with child collections sorted by ID. Repository authorization
uses the same graph-before-agent order. Specialist creation, specialist edge
changes, workflow-diagram saves, and agent deletion must follow this protocol;
reversing it can deadlock a PostgreSQL transaction that is simultaneously
checking repository membership. Fresh locked reads also prevent a stale ORM
identity-map snapshot from restoring deleted or revoked workflow members.


## eco33 general-purpose media intent

The shared task-intent matcher recognizes direct animation and film-making requests (including
"animate", "film", and "motion graphic") when selecting permission-scoped MCP/OpenAPI write
operations. The workspace image/animation gate uses the same animation-language recognizer,
so a direct request to animate an asset is not accidentally treated as a still-image-only task.
Informational questions such as researching how to animate, and explicit negative instructions
such as "do not animate", do not authorize media-generation writes. This broadens capability
discovery without weakening tool grants, current-task authorization, or external-action approval.

The recurring-schedule tool is exposed to an agent only when the original user request includes
an explicit cadence and an operation. One-off tasks therefore cannot be misrouted into schedule
creation by a model selecting an unrelated available tool; dispatch-time authorization remains
in place as defence in depth. When an MP4 request omits production preferences, the native video
tool uses 5 seconds, 1080p, and 16:9. These are optional defaults, not blockers or reasons to
defer generation.


## eco33 general-purpose product and design intent

The shared side-effect intent matcher covers ordinary user language for creating digital
services, SaaS tools, workflow automations, software integrations, and microservices, in
addition to websites, apps, games, dashboards, and APIs. Visual creation also recognizes
direct requests to draw, sketch, or paint, including character portraits and concept art.
The internal product builder and image tool descriptions use the same broader vocabulary.
These additions improve tool selection across agents without adding tool grants: informational
research questions, ambiguous statements, and explicit negative instructions still do not
authorize a write or media-generation action.


## eco33 business revenue and unit-economics kernel

Every agent receives the deterministic `analyze_business_unit_economics` calculation tool.
It derives per-unit contribution and margin, period revenue and operating profit, whole-unit
break-even volume and revenue, and optional customer acquisition payback and lifetime
gross-profit/LTV-to-CAC metrics from explicit inputs. Results expose assumptions and
limitations; missing customer inputs produce null customer metrics rather than invented
values. Inputs are bounded and non-finite values, invalid costs, and derived amount overflow
are rejected.

This is a general business-building capability, not a guarantee of earnings or a demand
forecast. Agents should research relevant market and customer evidence, label all estimates,
and propose validation experiments. Business planning never authorizes advertising spend,
purchases, trades, invoices, customer charges, payments, or transfers; such side effects still
require the matching configured service, explicit task authorization, and permission/approval
gates.



## eco33 affiliate-marketing economics kernel

Every agent also receives `analyze_affiliate_marketing_economics`. It models a supplied funnel from sessions through link clicks and conversions, applies gross commission and a separate approval rate, and subtracts traffic and fixed costs. Results include expected clicks/conversions, estimated order sales, gross and approval-adjusted commissions, earnings per click, operating profit, and break-even sessions.

Traffic, click-through, conversion, order-value, commission, approval, and cost values remain explicit assumptions. Fractional funnel counts are expected values; they are not actual orders or earned commissions. Network attribution windows, cookie loss, commission tiers/caps, refunds and payout conditions must be validated from the selected affiliate programme's current records. The tool does not create or publish affiliate links, join programmes, buy traffic, charge customers, or move funds. Every agent receives the same capability; normal tool availability, external-action authorisation, service grants, and budget limits remain in force.



## eco33 affiliate campaign reporting and cash reconciliation

Every agent also receives `analyze_affiliate_campaign_performance` for actual affiliate-network reports. It accepts same-cohort sessions, clicks, conversions, orders, attributed sales, gross commissions, approved commissions, optional paid commissions, and traffic/fixed costs. It calculates funnel conversion rates, average order value, costs per click/conversion, gross/approved/paid earnings per click, approval and payout rates, operating profit on approved commissions, cash result on paid commissions, and unpaid approved commission balances.

The tool labels its input as actual reported metrics but does not independently authenticate the report or connect to a network. Counts must be whole numbers; commissions must reconcile (paid cannot exceed approved, and approved cannot exceed gross) for the same attribution cohort. All currency amounts must use one currency. Approved but unpaid commissions remain receivables, not cash. Break-even sessions extrapolate the supplied cohort's blended unit economics and are a sensitivity measure, not a traffic or earnings forecast. Network fees, refund/attribution windows, clawbacks, payout holds, taxes, and minimum payout thresholds must be included in the supplied costs/terms or assessed separately. The calculation cannot join a program, publish links, buy traffic, or trigger a payout.


## eco33 affiliate CSV/JSON report ingestion

Every agent can use \`import_affiliate_report\` to normalize a user-supplied CSV or JSON export before campaign reconciliation. The agent must inspect the provider's current report definitions and supply an explicit mapping from the exact source column names to canonical sessions, clicks, conversions, orders, attributed sales, gross commissions, and approved commissions. Paid commissions and traffic/fixed costs are optional mappings. The import is bounded to 2 MB and 10,000 rows; it rejects malformed rows, duplicate headers or JSON object keys, repeated row IDs when a row-ID column is mapped, non-whole activity counts, inconsistent declared cohort/currency values, unsupported amounts, and commission totals that do not reconcile.

Each import declares exactly one cohort and currency. Optional source columns for cohort and currency are checked against those declarations. A mapped paid-commission field must be populated for all rows or blank for all rows; blank across the report remains unknown rather than becoming zero, while partially populated payout values are rejected. The importer aggregates rows using decimal arithmetic, then delegates to the same campaign reconciliation engine used for manually supplied totals. The raw report is not retained in the tool result.

This is local parsing of data supplied to the agent, not a network connector or source-authentication mechanism. Provider schemas, attribution definitions, reporting periods, refunds, reversals, payout holds, tax treatment and exchange rates still require current documentation and validation. The importer does not log in, fetch statements, join programmes, publish links, purchase traffic or move money; configured credentials and explicit action authorization are still required for any future network adapter or external side effect.


Row-level report period validation: an optional \`report_date\` source-column mapping is available for CSV/JSON imports. When mapped, the importer requires both period bounds and validates every row's strict ISO date against the inclusive reporting period. The integrity result records whether row-level date validation actually occurred; period metadata alone is not evidence that individual report rows fall inside the period.


## eco33 owner-approved connector continuation

A connected-service write that lacks the agent's saved operation grant pauses the
originating workflow at the exact unexecuted model tool call. The checkpoint retains the
current agent, tool history, remaining calls, planning/research context, counters, and the
specific pending action ID. The run enters `waiting_for_tool_approval`; it does not continue
to a final deliverable while a required write remains unresolved.

The owner decision is bound to that run, action ID, connector operation, target, and exact
arguments. An approval without a persistence option is a one-invocation grant: it does not
modify the agent's saved write permissions. The action is marked `authorized`, then the
original run is queued from its checkpoint. The resumed agent consumes the authorization
through the same action fingerprint and dispatch path used by other connector writes. A
denial or a revoked/changed service also resumes the agent with the recorded decision so it
can adapt rather than leaving the workflow stranded.

The authorization endpoint no longer performs network writes for run-bound actions. The
resumed worker reserves the action fingerprint and commits `started` before dispatch;
completed and uncertain outcomes remain non-replayable. If the process stops after a remote
write but before persisting its result, recovery sees the started action and blocks an
automatic repeat. Legacy standalone action records without a workflow retain a conservative
direct-dispatch fallback, which also commits `started` before sending and records ambiguous
exceptions as `outcome_unknown`.

GitHub OAuth reconnect and disconnect also invalidate the native GitHub Tools connection:
pending approvals and queued one-time authorizations are revoked under the run-before-action
lock order, affected approval-paused workflows are resumed, and saved per-agent write grants
are cleared. A replacement token or account therefore cannot inherit old write authority;
the owner must re-grant writes after reconnecting.



## Pending-action revocation and workflow cleanup

Pending connector permission requests, pending supervised-action approvals, run-bound
one-time authorizations queued but not yet dispatched, and `started`/`outcome_unknown`
external actions are retained by history cleanup, including their originating run context.
Cleanup responses report pending approvals and uncertain external actions separately. Deleting an integration or removing an operation
from an agent's allowed operation scope revokes affected pending or authorized-but-undispatched
actions under the same run-before-action lock order and queues the matching paused workflow
from its checkpoint. An already-queued authorized run remains queued, but its revoked action cannot be
dispatched. Because the action was never sent, its invocation fingerprint is released so a
retry can request fresh authorization under the updated integration configuration. The agent
can then adapt to the missing or revoked capability instead of remaining stranded.

Updating or disabling an existing OpenAPI integration also revokes pending approvals and
queued one-time authorizations that have not yet dispatched, then queues affected paused
workflows. Replacing its API definition or authentication identity, including reconnecting
credentials, clears previously saved write grants; the workspace owner must grant write access
again against the updated contract or account.

Deleting an agent revokes both kinds of pending action and any queued one-time authorization
that has not yet dispatched. If that agent owns the paused or queued action, the originating
run is marked failed with a clear reason rather than remaining indefinitely queued for an
agent that no longer exists.

## eco34 agent-kernel numeric safety

Income-opportunity estimates accept only finite, representable numeric inputs. The kernel also rejects overflow or non-finite values in derived expected gross, net, risk-adjusted net, and hourly estimates. Invalid numeric payloads fail closed instead of producing NaN or Infinity in model-visible results or downstream JSON.

## eco34 mandatory verifier adapter capability

When an agent has an available model provider, its configured model adapter must implement the mandatory independent `verify_task_result` pass. If the provider is available but the adapter lacks that capability, the kernel records `INCOMPLETE / NOT VERIFIED`, marks the work step `partial`, includes the blocker in the agent handoff, and prevents the missing verifier from being interpreted as success. A missing provider remains a separate blocked-verification condition.


## eco37 immutable agent runtime snapshots

Each durable workflow checkpoint carries a versioned, SHA-256 checked snapshot of
the execution configuration for every current participant, including specialists
that join dynamically. The snapshot covers the task/query, supplemental question,
name and description, model, system instructions, token limit, research settings,
agent configuration, and shared workspace context. A resumed worker verifies the
snapshot and exact participant set, then restores those execution fields before
constructing prompts or selecting model providers. This prevents a queued, paused,
or approval-gated run from silently changing its task or instructions after an
agent is edited.

The snapshot is deliberately not an authorization snapshot. The agent must still
exist and be enabled, and its parent identity must remain unchanged. Provider
availability and credentials, connected-service versions, per-agent operation
grants, write permissions, owner approvals, and pending-action status are read
from live workspace records. A configuration snapshot can preserve what the run
was asked to do, but it can never preserve or create permission to do it.

Newly spawned specialists are added to the same checkpoint snapshot before the
next durable pause or resume boundary. The snapshot is preserved through active
agent pauses, batch checkpoints, skipped dependencies, completed-agent
checkpoints, and supervised review. Older checkpoints without this field receive
a one-time baseline snapshot when first resumed, while retaining the existing
live-enabled and authorization checks.

Validation evidence for this increment is in
`backend/tests/test_agent_runtime_snapshot.py` and
`backend/tests/test_agent_core.py`. These cover queue-time persistence,
snapshot integrity and isolation, specialist inheritance, and live parent
revocation. End-to-end restart, owner approval, dynamic delegation, and
concurrent agent-edit behavior remain part of the broader owner-requirements
certification and are not marked complete.


## eco37 private repository first-use and caller scope

Each agent's private repository is provisioned by a unique `owner_agent_id`
constraint. First-use creation isolates the insert inside a savepoint and, when
a competing request wins the unique insert, reloads and returns that winner
without rolling back the caller's wider workflow transaction. The runtime's
private-repository tool schema intentionally accepts no agent or repository
identifier; the orchestrator supplies the currently executing agent ID. Private
tool transcripts are not propagated through downstream handoffs. Owner uploads
remain on the separately authorized private-repository endpoint.

Regression coverage in `backend/tests/test_agent_private_repository.py`
simulates a duplicate-owner insert and verifies recovery, and checks that the
agent-facing tool schema cannot be used to select another agent's private
repository. This does not substitute for a live multi-transaction PostgreSQL
concurrency test; the isolation requirement remains partial until that and
cross-agent lifecycle scenarios are demonstrated.


## eco37 live PostgreSQL private-repository first-use race

The backend CI suite runs `backend/tests/test_agent_private_repository_postgres.py`
against an isolated temporary PostgreSQL database. Two independent transactions
exercise simultaneous first use for the same agent: the first insert remains
uncommitted while the second reaches and waits on the unique-owner constraint.
After the winner commits, the losing request must roll back only its savepoint,
reload the same repository, and continue using and committing its surrounding
transaction. The test observes the PostgreSQL lock wait directly, so it proves
a real database race rather than only simulating an integrity exception.

This validates the private-repository creation race only. Cross-agent access,
parent/child restructuring and deletion, and broader shared-repository
concurrency remain separate acceptance requirements.


## eco37 shared-repository membership freshness and revocation fencing

Group and workflow-wide repository access must be checked against current persisted
state, not a cached ORM object. Before an individual repository operation, the
kernel locks the saved workflow diagram and enabled Agent rows, then locks and
refreshes the repository row before checking the caller's membership. The
diagram-before-Agent-before-repository order matches specialist mutations and
repository authorization. Read operations use the same refresh as writes because
stale group membership is also an information-disclosure risk.

Paginated repository discovery refreshes ORM rows before applying exact group
membership checks. PostgreSQL integration coverage verifies cached membership
cannot keep a former team member authorized for reads or discovery, and that
saved-workflow removal waits for an already-authorized repository transaction
to finish before later operations are denied.

This does not yet certify cross-group concurrent restructuring or every
parent/child lifecycle and deletion path.


Shared repository context hydration now obtains its saved enabled-agent set
through that same locked refresh helper instead of reading WorkflowDiagram
through a potentially stale identity-map object. Thus repository names and
file manifests placed in an agent prompt are filtered against current saved
workflow membership and live enabled state.


## eco37 autonomous parent-agent delegation synthesis

Delegation now ends with a first-class parent synthesis stage. After each agent
and specialist has executed, the kernel gathers each parent's direct children's
assigned query, user question, latest execution status, and durable work output.
It then calls the parent's text-only completion method with the original
workflow request, the parent's assigned task, its own work before delegation,
and the specialist report. The call exposes no tools and therefore cannot
repeat or initiate external side effects.

Nested teams are processed bottom-up. An intermediate specialist that manages
its own children first receives an integrated result; that result and its
aggregation status then become the contribution to its parent. The root parent
therefore receives an integrated team result rather than only the last terminal
specialist's message.

Every roll-up is persisted as an `AgentExecution` with
`phase='aggregation'`. The record identifies the parent and direct child IDs,
captures the synthesis method and output, and marks itself partial if the
parent or any direct child did not complete. Parent-model token usage is
recorded under the `delegation_synthesis` operation. If the parent model call
is unavailable, a deterministic roll-up retains the original parent output and
each specialist's task, status and result. It does not silently discard failed
or partial work.

The user-facing result contains top-level parent synthesis plus any independent
terminal branches. Recursive and model-powered aggregation behavior is covered
by `backend/tests/test_orchestrator.py`. Concurrent auto-spawn policy,
delegation cancellation, child budget ceilings, and restart recovery during the
synthesis stage are still separate certification tasks.


## Contract-driven specialist delegation

Parent agents can provide a structured deliverable contract when creating a
specialist. The contract supports up to eight distinct, bounded acceptance
criteria and an optional requested output format. The kernel validates and
normalizes the fields, persists them in the child agent configuration, and
adds them to the child instructions as acceptance conditions—not as extra
permission or authority. If the resulting instructions exceed the existing
12,000-character limit, creation is rejected with a clear request to shorten
the instructions or contract.

The parent's final no-tools synthesis receives each child's contract alongside
its task, status, and deliverable. It is instructed to assess every criterion
as met, not met, or unverifiable using concrete evidence, and to preserve
incomplete outcomes. The contract is carried by the existing agent runtime
snapshot and requires no schema migration. This improves task allocation and
result evaluation; full automated revision loops and enforceable child spend
ceilings remain separate capabilities to develop.


## Parent-assigned specialist expense ceilings

The specialist creation tool accepts an optional `budget_limit` in the
workspace budget currency. When supplied, the kernel allocates that amount to
the new direct child through the existing serialized workspace budget ledger,
records the parent as allocator, and carries the allocation into the child's
runtime snapshot and delegation contract. The child is told to check its live
ledger and the parent receives the cap in its final synthesis context.

An explicit per-agent allocation is enforced by `record_budget_expense` even
when the workspace has no global ceiling. With a configured workspace ceiling,
the child must also have an allocation and each expense is checked against
both the child's remaining allocation and the ecosystem's remaining limit.
Failed child allocation does not leave a partially created specialist.

This is a ceiling on verified actual expenses recorded in the ledger. It is
not a provider token-price estimate, does not automatically infer an external
service's charge, and does not authorize a purchase, payment, trade, invoice,
or other external write. Existing task authorization and owner-approval rules
remain mandatory; automatic pre-dispatch cost reservation for arbitrary
connected tools remains future work.


## Durable structured acceptance assessment

For every direct specialist with an acceptance contract, the parent receives a
separate read-only evaluation pass after synthesis. The kernel requires strict
JSON keyed by the saved child ID and exact criterion text, validates the
allowed statuses (`met`, `not_met`, `unverifiable`), and requires concrete
evidence for a `met` result. Missing, duplicate, malformed, or unsupported
assessment records fail closed to `unverifiable`; a failed/partial child cannot
be marked as having met a criterion.

The criterion-by-criterion result is stored in the existing
`AgentExecution.execution_plan` JSON column on the parent's durable
aggregation record, with evaluator method and verified/required counts. A
human-readable assessment is also included in the aggregation output. The
assessment pass is tool-free and separately usage-metered. A parent aggregation
is marked partial unless every contracted criterion is explicitly assessed as
met. This makes contract acceptance observable and prevents a successful
synthesis paragraph from masking unverified delegated deliverables.

The assessment now supports one bounded text-only parent-directed revision
round followed by re-assessment. Tool-enabled artifact repair, additional
revision rounds, and full restart recovery remain separate capabilities to
implement.


## Bounded parent-directed specialist revision

When a parent's structured acceptance assessment finds `not_met` or
`unverifiable` criteria, it can supply a concise correction request. The kernel
allows at most one revision round per specialist in a workflow run. The
specialist receives the exact failed criteria, evidence gap, parent correction,
original assignment, and prior deliverable. The revised result is passed back
through the parent's acceptance evaluator; the parent synthesis is regenerated
from the revised deliverable.

The first revision path is deliberately text-only and tool-free. It cannot
repeat external writes, create more specialists, send communications, or spend
money. Revision attempts are reserved in the durable run checkpoint before
calling the model, then the revision step, output, and attempt status are
persisted. A resumed worker will not repeat an already-reserved revision; an
interrupted attempt remains incomplete and the acceptance gate stays closed.
Revision usage is metered separately, and the durable aggregation record stores
the criteria revised, attempt count, result, and final evidence assessment.

This is the bounded content-correction path, not yet an artifact-writing or
tool-enabled repair loop. Authorized repository/product changes, external
actions requiring approval, multiple revision rounds, and recovery of an
interrupted text-generation call remain separate capabilities.

# eco45 project status

**Updated:** 2026-12-25  
**Active branch:** `eco45`  
**Base branch:** `main`  
**Base revision:** `d3d126b06947a466c59bb6b853ef632149ad9f75`  
**Implementation head covered by this status:** `f2041090e758ab1335f1a4cd6251a4cc585c4f57`

This is the single current progress record. The mandatory [owner directive](direct-instructions-from-the-owner.md) is preserved unchanged and remains authoritative. Earlier dated progress entries have been consolidated into this current status; the full implementation history remains available in Git. The `docs/` directory contains only the owner directive and this canonical progress record.

## Mission and mandatory architecture

Build a general-purpose, self-operating, real-world AI ecosystem—not a task-specific assistant. Each agent must be versatile, able to operate independently and proactively, and able to work with other agents without being locked into a narrow role.

The implementation must continue to satisfy these owner requirements:

- **Plan before action:** analyze the query, evaluate requirements and constraints, establish goals and acceptance criteria, plan strategy, identify prerequisites and risks, then execute and verify.
- **Independent and connected execution:** each agent can run independently or as a connected workflow node with explicit input/output handoff, dependencies, cycle checks and ordered execution.
- **Context continuity:** preserve private session memory, workflow-shared context, run history, checkpoints and direct-successor handoffs while enforcing ownership and participant boundaries.
- **Bounded agent collaboration:** parent agents may create and assign child-agent work within workflow limits, coordinate dependency waves and evaluate specialist results.
- **Two workflow modes:** unsupervised mode may return a completed result at stream end; supervised mode adds independent review and an owner approval/revision gate that routes feedback to the responsible agent.
- **Repository architecture:** agent-private repositories, group repositories, workflow/workspace-shared repositories and a connected-tools repository with appropriate scope and ownership enforcement.
- **Versatile tools:** agents can use approved built-in, MCP and OpenAPI capabilities across research, software, business, finance, media, communications, repositories and workflow operations. Capability labels guide routing; they must not become role restrictions.
- **Permission governance:** discovery is not authorization. Per-agent operation grants, write grants, owner approval, task intent and audit remain distinct. Do not introduce capability restrictions without the owner's prior approval.
- **Verified outputs:** agents should create and test actual deliverables where supported, retain evidence for the exact artifact revision, and report blockers and verification limits accurately.
- **Commercial objective:** support multiple lawful routes to value creation and revenue, not only employment or task marketplaces. Distinguish opportunity, buyer interest, agreement, invoice, pending payment and reconciled received cash.

## Current implemented foundations

- Shared plan-first kernel and agent preflight, tool preflight, runtime capability snapshots and result verification.
- Independent and connected workflows, bounded child-agent delegation, execution leases, idempotent action replay guards, durable checkpoints and workflow session history.
- Agent-private memory and repositories, workflow-shared memory, private product artifacts, group-repository handoffs and repository version history.
- Scoped MCP/OpenAPI tool catalogues, per-agent permissions, explicit write authorization, pending-action approval and revocation paths.
- Product creation and revision, sandboxed Python/Node checks, offline build and document/data validation, and revision-pinned check history.
- Commercial planning, business-model evaluation, owner-attested validation evidence, go-to-market plans, channel measurement, prospect progression, paid-pilot delivery records, invoice workflows and a signature-verified, reversal-aware income ledger.
- Owner-invoked, read-only connector verification for supported GitHub OAuth, Google Workspace OAuth, MCP and OpenAPI connectors. Unsupported connector types remain clearly blocked instead of being probed with generic writes.

## Latest implementation: whole-task capability coverage for universal execution

**Implementation commits:**
- Capability coverage aggregation: [`4bb8c06`](https://github.com/ldc902/AI-ecosystem/commit/4bb8c0605c1aea9f989303fc4ea5152523a7e63d)
- Orchestrator execution-context integration: [`f103bd1`](https://github.com/ldc902/AI-ecosystem/commit/f103bd13e3e9bc78928e7510b24771243e257b19)
- Work-unit/domain pair coverage accounting: [`95574ea`](https://github.com/ldc902/AI-ecosystem/commit/95574ea913c293bcdd929aeb41fa5372759ffa98)
- Cross-domain regression scenario and wording correction: [`5c6ab31`](https://github.com/ldc902/AI-ecosystem/commit/5c6ab31b1723fb60a8a99ce7e8211265e81cee97)

The universal agent kernel now receives one aggregate view of capability coverage across the entire task, in addition to the existing per-work-unit tool routes.

- Added `summarize_execution_capability_coverage` and attached its result to `build_execution_capability_routes`.
- The summary reports mapped, partially mapped and capability-gap work units; unclassified work units; work units with recommended tools or discovery options; required/mapped/missing domains; and concrete candidate tool names.
- Coverage is calculated over **work-unit/domain pairs**, not only unique domain labels. If a finance route is available for one work unit but missing for another, the summary preserves that partial gap rather than falsely reporting complete finance coverage.
- Uncatalogued tasks remain visible as unclassified work units. When live connected tool descriptions identify a plausible candidate, the candidate is reported without pretending that a domain label was recognized.
- The orchestrator injects this task-wide summary into the executing agent's live capability context and directs the agent to resolve missing or uncatalogued work by inspecting exact exposed schemas, discovering suitable capabilities, or creating a safe local deliverable.
- The agent is instructed to continue useful independent work while resolving capability gaps and not to declare the task complete until required deliverables have acceptance evidence.
- The summary explicitly distinguishes routing availability from schema suitability, authorization, execution, success and acceptance evidence. It does not grant permissions or change tool visibility.
- Added a regression scenario spanning research, software engineering, finance, customer support and an unfamiliar music-archive transcription task. It verifies partial coverage, candidate discovery for the unclassified task, and truthful evidence boundaries.
- No database migration, new permission, external integration, provider call, publication, communication, purchase, payment, spending or deployment was introduced.

This is a shared kernel/orchestrator improvement: the same whole-task coverage mechanism applies to every agent and every workflow rather than adding a feature for one commercial or professional domain.

## Integrated cross-domain execution and real sandbox regression

**Commits:**
- Initial end-to-end scenario: [202d54f](https://github.com/ldc902/AI-ecosystem/commit/202d54f3cafb4ec1b39ee483c946fca3de3a87bb)
- Normal/real worker test modes: [18ce49a](https://github.com/ldc902/AI-ecosystem/commit/18ce49a3801bc46ede3e864841470acdac7074c4)
- CI worker round-trip: [cd87c84](https://github.com/ldc902/AI-ecosystem/commit/cd87c84192ddb620dcbe90a9b54ed14d0ac1d58c)
- Shared job-directory ownership setup: [4c6ebe2](https://github.com/ldc902/AI-ecosystem/commit/4c6ebe260e90b441a62b2e3a5893eb88d33d8f37)
- Generated JavaScript behavior checks: [6fff67a](https://github.com/ldc902/AI-ecosystem/commit/6fff67a6d308f9957add458b37d2149f00006771)
- Product-revision evidence assertions: [f204109](https://github.com/ldc902/AI-ecosystem/commit/f2041090e758ab1335f1a4cd6251a4cc585c4f57)

The integrated scenario exercises one ordinary research-profile agent across finance, analysis, software construction and verification in a single AgentOrchestrator run:

1. It calculates unit economics from explicit sample assumptions.
2. It creates a five-file browser-product workspace artifact: README, HTML, CSS, application JavaScript and a Node behavior test.
3. It requests a JavaScript syntax check for app.js.
4. After seeing the syntax-check result, it requests execution of app.test.js.
5. The behavior test asserts both the correct-answer and wrong-answer feedback paths.
6. The orchestrator persists the product, tool-action receipts, task-wide capability summary and completion result.

The same test now has two execution modes:

- **Normal backend suite:** retains a deterministic sandbox stub so the large backend suite remains fast and does not require Docker.
- **Dedicated sandbox CI job:** reruns the same orchestrator test with SANDBOX_ENABLED=true, no sandbox mock, and the production queue-backed run_product_sandbox path. A real Docker worker consumes the job from the shared inbox and returns its result through the outbox. The worker is isolated with --network none, a read-only container filesystem, dropped capabilities (only the required UID/GID transition capabilities are restored), no-new-privileges, memory/CPU/PID limits and a bounded temporary filesystem.

The real-worker run passed in CI: **1 test passed in 3.78 seconds**. It confirms the agent-to-backend-to-worker queue round trip and that generated JavaScript was actually parsed and executed by Node inside the isolated worker. The behavior test printed “Quiz behavior checks passed.”

The regression also checks the persisted evidence, not just the response text:

- Both node_check and node_run action records are present and marked executed.
- Both receipts reference the same 64-character SHA-256 fingerprint and the same five-file product revision.
- The fingerprint algorithm and file count match in each action's persisted arguments and result.
- Each result reports a passed status and the separate network-disabled execution environment.
- In real-worker mode, the saved receipts also contain valid worker job IDs.

The task-wide capability summary is verified before the first tool call and in the persisted execution plan. The scenario checks finance, analysis, engineering, games and product domains, mapped routes, live tool recommendations, and the summary's explicit evidence boundary.

**Verification boundary:** this CI scenario executes Node code in the isolated worker; it does not launch a browser to exercise the generated page, validate visual rendering, publish the product, access external providers, or prove production deployment. The frontend app's own production/runtime checks are separately reported below. The sample economics are assumption-based calculations, not market forecasts. No runtime permissions, provider grants, database schema, production configuration, external services, communications, purchases, payments or deployment were changed by this increment.

## Recent UI increment: per-agent connector revocation

The connector permission editor now has a confirmation-protected **Revoke all access** action for each agent/service pair.

- The action clears every operation grant for the selected agent and selected connector only; it does not alter other agents or connectors.
- It reuses the existing permission endpoint and revocation path. Invalid pending approvals are revoked and the exact paused workflow can resume through existing recovery.
- The UI warns that a request already in progress may finish; revocation is not misrepresented as cancelling an already-dispatched external request.
- The owner can later restore selected permissions through the existing granular editor.
- Frontend type-check, Next.js production build, runtime/API rewrite smoke, standalone Docker build and Docker container/API proxy smoke all passed on implementation head [`3919cc6`](https://github.com/ldc902/AI-ecosystem/commit/3919cc6fc75d34e3ad950da6dead88ceb2d01e7b) in workflow [#51811640650](https://github.com/ldc902/AI-ecosystem/actions/runs/51811640650), rerun attempt 3. Other jobs in that superseded workflow were cancelled; they are not reported as passed.

## Verification and release state

- Exact implementation head [f204109](https://github.com/ldc902/AI-ecosystem/commit/f2041090e758ab1335f1a4cd6251a4cc585c4f57) passed pull-request workflow [#51818663562](https://github.com/ldc902/AI-ecosystem/actions/runs/51818663562). All five jobs completed successfully.
- Backend: **1,492 passed, 6 warnings in 85.06 seconds**. This includes the strengthened cross-domain regression and the existing parallel-specialist and independent-review tests.
- SQLite migrations, repeated PostgreSQL migrations, partial-migration recovery and legacy Alembic-version upgrade all passed.
- The isolated sandbox job passed both its worker-policy smoke test and the new real orchestrator-to-worker product integration. The real integration returned a passing result for the JavaScript syntax check and behavior test.
- The isolated public-browser DNS-pinning/no-direct-egress smoke test passed.
- Frontend type-check, production build, runtime/API rewrite smoke test, standalone Docker build and container/API proxy smoke test all passed in the exact-head pull-request workflow.
- One separate push-workflow attempt stopped after 1,049 passing tests on a timing-sensitive assertion in an existing parallel-specialist concurrency test. The pull-request workflow on the same exact commit then passed the full 1,492-test suite, including that test. A failed-job-only retry is also running on the push workflow; the successful exact-head pull-request run is the recorded complete validation.
- The owner directive remains unchanged. The docs/ directory contains exactly the owner directive and this single canonical progress record; older progress records remain consolidated.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against main. It has not been merged or deployed.

CI success demonstrates only the checks actually run. A configured provider is not proof that inference succeeds; a catalogue entry is not proof of authorization; a prototype or interested prospect is not a customer; an agreement or invoice is not received cash. Only trusted, reconciled ledger evidence establishes received income. No production-readiness, live customer, received revenue or deployment claim is made here.
## Remaining production gates

1. Configure real model providers and required integrations, then explicitly verify live credentials and permission grants against the services actually enabled.
2. Complete HTTPS/reverse-proxy and CORS policy, managed secret handling, backups and restore drills, monitoring, retention, incident response and support procedures.
3. Validate supervised review/revision, durable recovery, repository privacy boundaries and bounded delegation under realistic multi-agent load.
4. Measure model/tool cost, queue latency, worker concurrency, sandbox capacity and failure recovery under representative workloads.
5. Complete a fully owner-authorized product-delivery-to-invoice-to-provider-reconciled-payment path before claiming production revenue or enabling unattended external commercial actions.

CI success demonstrates only the checks actually run. A configured provider is not proof that inference succeeds; a catalogue entry is not proof of authorization; a prototype or interested prospect is not a customer; an agreement or invoice is not received cash. Only trusted, reconciled ledger evidence establishes received income. No production-readiness, live customer, received revenue or deployment claim is made here.

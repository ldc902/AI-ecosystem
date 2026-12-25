# eco45 project status

**Updated:** 2026-12-25  
**Active branch:** `eco45`  
**Base branch:** `main`  
**Base revision:** `d3d126b06947a466c59bb6b853ef632149ad9f75`  
**Implementation head covered by this status:** `9cf18368013e04e3203cc47d9ede9480b801d324`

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

## Integrated cross-domain execution regression

**Commits:**
- End-to-end test enhancement: [`202d54f`](https://github.com/ldc902/AI-ecosystem/commit/202d54f3cafb4ec1b39ee483c946fca3de3a87bb)
- Corrected test-schema assertion: [`9cf1836`](https://github.com/ldc902/AI-ecosystem/commit/9cf18368013e04e3203cc47d9ede9480b801d324)

Strengthened the real `AgentOrchestrator` integration scenario for a single ordinary agent executing across multiple domains in one run:

1. The agent calculates business unit economics from supplied assumptions.
2. It creates a four-file interactive application product in the agent's workspace.
3. It invokes the product-check operation for the generated JavaScript.
4. The run retains the product, tool-action records and completion output.

The scenario now also verifies that:

- The whole-task capability coverage summary is present in the model's executable capability context before the first tool call.
- The persisted `AgentExecution.execution_plan` contains the task-wide coverage summary.
- The plan identifies the relevant finance, analysis, engineering, games and product domains.
- At least one live domain route is mapped and candidate tool recommendations are drawn from the actual first-turn tool inventory.
- The coverage record maintains its evidence boundary: routing is not authorization, execution evidence or proof of acceptance.

The test uses a deterministic stub for the sandbox result. It proves that the orchestrator calls the product-check tool and persists its successful result; it does not replace the separate isolated-container policy test or claim that this fixture itself runs a real Node.js process. The real isolated sandbox policy smoke test is tracked separately in CI.

The sample product fixture is generic and English-only. No runtime permissions, provider behavior, external services, database schema or agent-role restrictions were changed in this increment.

## ## Recent UI increment: per-agent connector revocation

The connector permission editor now has a confirmation-protected **Revoke all access** action for each agent/service pair.

- The action clears every operation grant for the selected agent and selected connector only; it does not alter other agents or connectors.
- It reuses the existing permission endpoint and revocation path. Invalid pending approvals are revoked and the exact paused workflow can resume through existing recovery.
- The UI warns that a request already in progress may finish; revocation is not misrepresented as cancelling an already-dispatched external request.
- The owner can later restore selected permissions through the existing granular editor.
- Frontend type-check, Next.js production build, runtime/API rewrite smoke, standalone Docker build and Docker container/API proxy smoke all passed on implementation head [`3919cc6`](https://github.com/ldc902/AI-ecosystem/commit/3919cc6fc75d34e3ad950da6dead88ceb2d01e7b) in workflow [#51811640650](https://github.com/ldc902/AI-ecosystem/actions/runs/51811640650), rerun attempt 3. Other jobs in that superseded workflow were cancelled; they are not reported as passed.

## Verification and release state

- Latest exact branch head [`9cf1836`](https://github.com/ldc902/AI-ecosystem/commit/9cf18368013e04e3203cc47d9ede9480b801d324) passed push workflow [#51815754216](https://github.com/ldc902/AI-ecosystem/actions/runs/51815754216).
- Backend: **1,492 passed, 6 warnings in 71.79 seconds**. The strengthened single-agent cross-domain orchestration test passed in the full suite.
- SQLite migrations, repeated PostgreSQL migrations, partial-migration recovery and legacy Alembic-version upgrade all passed.
- Isolated sandbox-container policy smoke test passed.
- Isolated public-browser DNS-pinning/no-direct-egress smoke test passed.
- Frontend type-check/production/container checks were skipped by changed-component detection because the latest increment changed only backend test code. They were not counted as checks for this exact head.
- The preceding whole-task coverage implementation [`5c6ab31`](https://github.com/ldc902/AI-ecosystem/commit/5c6ab31b1723fb60a8a99ce7e8211265e81cee97) also passed the full backend suite: 1,492 passed, 6 warnings. The current increment strengthens its actual orchestrator-path coverage.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`. It has not been merged or deployed.

## Remaining production gates

1. Configure real model providers and required integrations, then explicitly verify live credentials and permission grants against the services actually enabled.
2. Complete HTTPS/reverse-proxy and CORS policy, managed secret handling, backups and restore drills, monitoring, retention, incident response and support procedures.
3. Validate supervised review/revision, durable recovery, repository privacy boundaries and bounded delegation under realistic multi-agent load.
4. Measure model/tool cost, queue latency, worker concurrency, sandbox capacity and failure recovery under representative workloads.
5. Complete a fully owner-authorized product-delivery-to-invoice-to-provider-reconciled-payment path before claiming production revenue or enabling unattended external commercial actions.

CI success demonstrates only the checks actually run. A configured provider is not proof that inference succeeds; a catalogue entry is not proof of authorization; a prototype or interested prospect is not a customer; an agreement or invoice is not received cash. Only trusted, reconciled ledger evidence establishes received income. No production-readiness, live customer, received revenue or deployment claim is made here.

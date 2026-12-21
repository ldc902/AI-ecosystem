# System architecture and owner-requirement map

This document describes the implementation visible in the repository at the `eco44` branch baseline. The owner directive in [direct-instructions-from-the-owner.md](direct-instructions-from-the-owner.md) is authoritative.

## Runtime layers

| Layer | Implementation | Responsibility |
|---|---|---|
| Workspace UI | `frontend/src/App.tsx`, `frontend/src/api.ts` | Agent authoring, workflow graph, tools, repositories, sessions, run history, supervised review and owner decisions. |
| API and lifecycle | `backend/app/main.py` | FastAPI routes, startup/shutdown, queue dispatch, resumptions, scheduler and integration management. |
| Agent kernel | `backend/app/agent_core.py`, `agent_planning.py`, `universal_agent.py` | General-purpose agent contract, mandatory pre-action plan, private/shared memory, bounded delegation, budgets, and work-unit acceptance. |
| Orchestration | `backend/app/orchestrator.py` | Directed acyclic workflow execution, parallel-ready upstream branches, handoff envelopes, checkpointing, tool invocation, child-agent expansion, review and resume. |
| Persistence | `backend/app/models.py`, `backend/alembic/versions/` | Durable agents, runs, sessions, memory, repositories, integrations, usage, budgets and income records. |
| Tool services | `backend/app/tooling.py`, `mcp_registry.py`, `native_services.py` | Connected MCP/OpenAPI operations and native provider capabilities. |
| Execution isolation | `sandbox/`, `browser/`, `browser-proxy/`, `docker-compose.yml` | Isolated code execution and browser execution with separately controlled network access. |

## Agent execution lifecycle

1. **Accept and scope the request.** A run is either a standalone agent invocation or a workflow. Run-scoped queries do not overwrite an agent's saved defaults. A workflow may define explicit graph edges; older requests without edges retain ordered-chain behavior.
2. **Analyze, evaluate and plan before actions.** The universal operating contract requires analysis, feasibility and benefit evaluation, dependencies, risks, an ordered strategy, execution, verification and durable learning. The planner requires goal, acceptance criteria, known context, unknowns/prerequisites, ordered strategy, risk/permission gates, and verification criteria. It produces a structured execution-plan record and capability routes.
3. **Resolve actual capabilities.** Built-in and connected operations are discovered from the live runtime. Per-agent grants and write permissions determine which connected operations are exposed. Capability-domain labels are routing hints, not agent specialty limits or permission grants.
4. **Execute graph participants.** Source agents start from their own query. Connected downstream agents receive a handoff envelope containing the source query, relevant context, response and shareable memory. The envelope filters private tool transcripts. Independent agent runs and connected workflow runs are both supported.
5. **Delegate bounded work.** A parent may create or reuse a limited number of child agents, assign explicit work-unit contracts and define direct-child connections/dependencies. Child agents inherit relevant runtime instructions but still use their own private memory/repository and current live authorization.
6. **Verify and complete.** Work-unit acceptance and evidence are tracked separately from successful tool invocation. Durable run checkpoints, execution leases and external-action replay guards protect resumable workflows from ambiguous retries.
7. **Review and obtain the user decision.** Unsupervised mode returns the workflow output when the stream ends. Supervised mode adds an independent persistent reviewer; findings can route revisions back to responsible agents. The result is not released as approved until the user approves it. User feedback can trigger a resumable revision.

## Data and tool repositories

- **Agent-private data:** `WorkspaceRepository.scope = 'agent'` gives each agent a private repository owned by that agent. `AgentMemoryEntry` stores private session-scoped working memory.
- **Workflow/group sharing:** `WorkspaceRepository.scope = 'group'` and participant-scoped `WorkflowMemoryEntry` provide shared material for a selected team/workflow. The workspace-level scopes also support workspace-wide shared material.
- **Version history:** `WorkspaceRepositoryFileVersion` stores immutable prior versions for shared-repository files; repository mutation locks serialize competing changes.
- **Connected-tools repository:** `IntegrationConnection` stores connected MCP/OpenAPI services and native service integrations. `AgentIntegrationAccess` records per-agent operation and write grants. Tool discovery alone does not grant invocation authority.
- **Privacy boundary:** Private memory and tool transcripts are not copied wholesale into shared workflow context. Handoff data is filtered and carries provenance.

## Revenue-oriented operations

The project already includes a revenue-supporting workflow rather than treating an opportunity estimate as income:

- **Discovery and evidence:** `income_discovery_runtime.py` discovers and normalizes external opportunity leads. Assessments require source verification and recorded evidence; material unknowns keep the assessment incomplete rather than inventing economics.
- **Qualification and proposal preparation:** Opportunity records move through explicit states. Proposal drafts are hash-bound to their destination; edits invalidate prior approval.
- **Human approval and submission handoff:** Owners explicitly approve the exact draft and destination. The handoff is one-time and auditable; the current workflow does not silently submit applications or proposals to third parties.
- **Delivery and invoicing:** Delivery milestones, invoice preparation/approval/issuance and payment reconciliation are tracked against the opportunity.
- **Verified-income ledger:** Timestamped HMAC-signed provider webhooks are normalized into an idempotent payout ledger. Only verified credited/settled receipts count as received income; conflicting duplicate events are rejected.

This supports the monetization objective with a verifiable operational trail. It is not a promise of revenue, and an assessed opportunity or prepared proposal is never counted as earned income.

## Supervision, autonomy and owner approval

The saved workflow diagram exposes `supervised` and `unsupervised` modes and a workflow-level child-agent spawning switch. Current workflow persistence defaults to unsupervised mode, while the UI offers supervised mode as the review-and-approval path. Scheduled autonomy is persisted separately and has idempotency and failure limits.

External write actions, credentials, budgets, and owner approvals are checked at execution time. This is an authorization boundary around operations, not a task-specialty restriction. Do not add capability restrictions to agents without the prior owner approval required by the directive.

## Deployment topology

Compose runs PostgreSQL, the FastAPI backend, Next.js frontend, a network-isolated sandbox worker, and a browser worker whose network egress is mediated by the browser proxy. Ollama is an optional profile. The backend container applies Alembic migrations before starting Uvicorn.

## Owner requirement coverage

| Owner requirement | Evidence in the codebase | Review status |
|---|---|---|
| Every agent is general-purpose and can work independently | `universal_agent.py`, standalone run API, agent runtime | Implemented in kernel contract and execution entry points. |
| Analyze/evaluate/plan before acting | `agent_planning.py`, structured execution plans and tests | Implemented; model plan validation has a kernel fallback. |
| Preserve session and agent memory | `AgentMemoryEntry`, `WorkflowMemoryEntry`, `WorkflowSession` | Implemented with bounded recall and privacy tests. |
| Pass query/context/response/memory downstream | `WorkflowHandoffEnvelope`, orchestrator handoff persistence | Implemented with provenance and privacy filtering. |
| Independent and connected workflow modes | Standalone execution plus DAG graph/ports | Implemented. |
| Parent-created child agents and constraints | `agent_core.py`, delegation contracts, dependency graph | Implemented with runtime caps and tests. |
| Unsupervised and supervised operation | Workflow mode, persistent reviewer and decision endpoints | Implemented; supervised mode is opt-in in persisted workflow settings. |
| Agent-private, all-agent shared and group-shared repositories | `WorkspaceRepository`, memory models, scoped authorization | Implemented; see current status for deployment validation still required. |
| Monetization and income tracking | `income_discovery_runtime.py`, `income_opportunities.py`, `income_ledger.py`, payout webhook and invoice routes | Implemented as evidence-gated opportunity assessment, exact-draft owner approval, manual submission handoff, delivery/invoice tracking and verified payout reconciliation; not automatic third-party submission. |
| Repository for connected tools | `IntegrationConnection`, native service catalogue, per-agent grants | Implemented as a connected integration/tool catalogue with agent-level access records. |

## Verification scope

The repository CI workflow runs backend tests and migrations, frontend type-check/build/runtime smoke tests, and isolated browser/sandbox checks when affected. A passing CI run verifies code paths and migrations; real provider, OAuth, browser, deployment, and business integrations still require environment-specific credentials and end-to-end validation.

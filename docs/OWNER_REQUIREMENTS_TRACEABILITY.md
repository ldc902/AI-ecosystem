# Owner requirements traceability and delivery plan

This document turns `docs/direct-instructions-from-the-owner.md` into an implementation ledger for the kernel. It is deliberately evidence-oriented: a model, table, endpoint, or test is evidence of a component, not proof that the complete owner requirement is satisfied.

Status vocabulary:
- **Present (partial)**: a concrete implementation exists, but end-to-end behavior or the full requirement still needs verification.
- **Gap**: no complete implementation has yet been established by this audit.
- **Not certified**: implementation may exist, but the available evidence does not prove the acceptance behavior.

## Requirement ledger

| Owner requirement | Current implementation evidence on eco36 | Assessment / next acceptance work |
| --- | --- | --- |
| Private repository per agent | `WorkspaceRepository` with `scope='agent'`, unique `owner_agent_id`; `agent_repository.py` derives repository from the calling agent | Present (partial). Prove isolation across every read/write/list/delete path, concurrent first-use, owner uploads, and child-agent boundaries. |
| Shared repository for all workflow agents | `WorkspaceRepository` supports workspace scope; `workspace_repository.py` and repository operation tools | Present (partial). Verify membership, workflow scoping, revocation, and concurrent mutation end to end. |
| Shared repository for a group of agents, manual or automatic creation | Users can create group repositories manually; agents can create them during workflows; specialist spawning now provisions one stable shared repository per parent/direct-child team, seeds a machine-maintained team roster, and expands membership as enabled specialists join. Per-agent private repositories remain separate. | Present (partial). Manual and automatic creation paths both exist; runtime tests cover team provisioning, membership expansion, idempotency, roster updates, and private-repository coexistence. Still prove membership revocation after restructuring and cross-group isolation under concurrent mutation. |
| Tool repository for connected tools | `IntegrationConnection` stores registry identity/version and live MCP inventory; manual `POST /api/v1/integrations/{id}/refresh` and the durable autonomy scheduler both refresh the latest active release. Scheduled refresh is bounded to 3 due entries per pass, uses row-level `SKIP LOCKED` claims, and has a 15-minute freshness window. Health status/time/error are persisted and surfaced in Tools UI. Per-agent grants are reconciled; changed contracts revoke pending writes and reset saved write grants; non-connected services are excluded from runtime tool catalogs and approval dispatch. | Present (partial). Manual and scheduled change-aware refresh are implemented. Still add registry browsing/ownership lifecycle and end-to-end revocation/reconnect evidence across concurrent runs. |
| Independent, proactive agent operation | Agent execution/orchestration, autonomy schedules, planning, and task tools | Present (partial). Prove an agent can independently analyze, plan, execute, verify, persist memory, and resume without relying on another agent. |
| Multitasking across research, engineering, business, finance, design, media, communications | Capability tool groups in `orchestrator.py`; financial, affiliate, media, GitHub, browser, email, and product modules | Present (partial). Audit each capability from user intent through permission, execution, artifact persistence, verification, and user-facing result. |
| Analyze, evaluate, plan, strategize before actions | `agent_planning.py` requires goal, acceptance criteria, constraints, unknowns, ordered strategy, risks/permissions, and verification sections | Present (partial). Make planning a hard pre-side-effect gate for every execution entry point, including resumed and delegated work. |
| Remember flow/session context and query history | `AgentMemoryEntry`, `WorkflowMemoryEntry`, memory retrieval and persistence | Present (partial). Verify bounded retention, retrieval relevance, session continuity, privacy, and correct treatment of untrusted recalled content. |
| Pass query, context, response, and memory to the next connected agent | `WorkflowHandoffEnvelope` persists version, producer, direct recipients, query, structured context, response, sanitized workflow memory, rendered compatibility payload, and privacy exclusions in the run checkpoint | Present (partial). Runtime validates producer/run/recipient provenance and sends envelopes only across configured incoming edges; still verify restart/resume, dynamic graph edits, fan-in, and privacy isolation end to end. |
| Independent and connected agents coexist | `WorkflowDiagram.connections`, stable topological execution, directed typed handoffs, and per-run `WorkflowExecutionSnapshot` with a digest over original agent IDs, edges, mode and delegation policy | Present (partial). A run retains its base graph after terminal completion; delegated child nodes/edges may extend but not rewrite the base graph. Still verify fan-in, concurrent canvas edits during running jobs, and end-to-end restart/resume. |
| Two ports per agent (input and output) | Agent canvas exposes a right-side output handle and left-side input handle; `WorkflowConnection` validates explicit ports; user-edited, auto-spawned, and parent-managed specialist edges are stored as output → input | Present (partial). A backfill normalizes existing saved edges and runtime tests cover specialist spawn/link paths. Still verify browser-to-database-to-run round-trip and graph snapshot behavior end to end. |
| Workflow-shared automatic child-agent spawning with bounded count | `WorkflowDiagram.auto_spawn_enabled`, per-run `allow_auto_spawn`, execution-boundary guard, durable parent relationship, 8 direct children/4 nesting levels/64 total workflow agents, per-child task and instructions, and bounded budget tools | Present (partial). Recursive spawn and dependency tests exist; still prove the workflow-wide switch across concurrent runs, child budget ceilings, cancellation, and result aggregation under failure. |
| Unsupervised mode (default) | `RunCreate.operating_mode` and database/API model defaults are unsupervised; explicit run payloads retain the workflow's selected mode | Present (partial). Unsupervised remains the API/scheduled default. The primary interactive UI retains supervised as its system-primary default; verify both paths through end-to-end runs and terminal verification. |
| Supervised mode as primary ecosystem mode | Primary interactive UI defaults to supervised; persisted workflow mode is shared by all agents in a run; orchestrator reviewer and user-approval states exist | Present (partial). Existing diagrams retain supervised mode through migration; still verify every terminal path, reviewer failure, revision routing, and final user approval. |
| User disagreement routed to the correct responsible agent | `decide_run` validates reviewer-supplied agent IDs, persists user feedback with direct recipient IDs, expands recomputation to downstream dependents, and clears stale outputs/handoffs/envelopes only in that scope; invalid or ambiguous routing falls back to the full workflow | Present (partial). Runtime tests verify feedback reaches only selected agents; decision-endpoint tests verify targeted downstream recomputation, unaffected upstream preservation, and safe full-workflow fallback. Still prove the complete agent-review → user-decision → revision → re-review lifecycle under restart and concurrency. |

## Delivery sequence for eco36

1. **Make workflow semantics explicit in the kernel.** Introduce a validated workflow execution contract: mode (default `unsupervised`), node identity, input/output ports, directed edges, and immutable run-time graph snapshot. Reject malformed or ambiguous edges before execution.
2. **Implement typed handoff envelopes.** Persist the upstream query, relevant context, response, and memory references as one versioned envelope. Deliver it to the immediate downstream agent only, with provenance and privacy labels. Make resume idempotent.
3. **Complete supervised review as a state machine.** Model agent review, approval/rejection, user review, user approval/rejection, revision routing, and final stop conditions as explicit durable states. A missing reviewer or unresolved rejection must never be treated as approval.
4. **Complete bounded delegation.** Make child-agent spawning a workflow-shared policy with hard limits, parent constraints, per-child task assignment, budget accounting, cancellation, and result aggregation.
5. **Operationalize the tool repository.** Provide a coherent connected-tool inventory and lifecycle with per-agent grants, least privilege, health/version metadata, revocation, and auditable use.
6. **Certify repository and memory boundaries.** Prove private, group, and workflow-wide isolation under concurrent access, handoffs, delegated execution, retries, and deletion.
7. **Prove end-to-end multitasking.** For each capability family, demonstrate plan → permission → action → artifact/result → independent verification → memory/handoff, including supervised approval where required.

## Definition of done

A requirement is complete only when:
- the behavior is implemented in the backend/kernel (not merely described in prompts or the frontend);
- authorization and privacy are enforced at the execution boundary;
- state survives process restart and supports safe retry/resume;
- positive, negative, cross-agent, and concurrency cases are covered;
- the end-to-end behavior is demonstrated with evidence; and
- the corresponding row above is updated from partial/not-certified to complete with links to implementation and validation evidence.

CI success alone is not requirement completion. This ledger must be updated as capabilities are implemented, and gaps must remain visible rather than being reported as complete.

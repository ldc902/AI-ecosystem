# Owner requirements traceability and delivery plan

This document turns `docs/direct-instructions-from-the-owner.md` into an implementation ledger for the kernel. It is deliberately evidence-oriented: a model, table, endpoint, or test is evidence of a component, not proof that the complete owner requirement is satisfied.

Status vocabulary:
- **Present (partial)**: a concrete implementation exists, but end-to-end behavior or the full requirement still needs verification.
- **Gap**: no complete implementation has yet been established by this audit.
- **Not certified**: implementation may exist, but the available evidence does not prove the acceptance behavior.

## Requirement ledger

| Owner requirement | Current implementation evidence on eco37 | Assessment / next acceptance work |
| --- | --- | --- |
| Private repository per agent | `WorkspaceRepository` with `scope='agent'`, unique `owner_agent_id`; `agent_repository.py` derives repository from the running agent, isolates first-use inserts in a savepoint, and recovers after a competing unique-owner insert. The agent-facing tool schema accepts no agent or repository selector; owner uploads use a separate endpoint. | Present (partial). Tests cover simulated duplicate-owner recovery, a live PostgreSQL two-transaction first-use race with an observed unique-index lock wait and post-savepoint transaction usability, agent-only tool schema, private file operations, owner uploads, and private-transcript handoff exclusion. Complete parent/child lifecycle isolation and cross-agent lifecycle tests remain outstanding. |
| Shared repository for all workflow agents | `WorkspaceRepository` supports workspace scope; `workspace_repository.py` and repository operation tools | Present (partial). Verify membership, workflow scoping, revocation, and concurrent mutation end to end. |
| Shared repository for a group of agents, manual or automatic creation | Users can create group repositories manually; agents can create them during workflows; specialist spawning provisions one stable shared repository per parent/direct-child team, seeds a machine-maintained roster, and updates membership as enabled direct specialists change. Per-agent private repositories remain separate. | Present (partial). Runtime tests cover manual/automatic provisioning, membership expansion, roster updates, and private coexistence. A new PostgreSQL test proves stale same-session membership is refreshed for reads and listing, and that workflow removal serializes against an in-flight authorized write. Still prove cross-group isolation during concurrent reconfiguration, and full parent/child restructuring lifecycle behavior. |
| Tool repository for connected tools | `IntegrationConnection` stores registry identity/version and live MCP inventory. Tools UI now searches the official MCP Registry, displays non-secret endpoint/header requirements, and connects public Streamable HTTP servers through `POST /api/v1/integrations/mcp`. Owner-supplied headers and endpoint variables are stored in one encrypted bundle; refresh reuses it and strips supplied values from clear-text remote configuration. Each newly connected service provisions safe per-agent operation grants with all writes disabled. Manual and scheduled refresh re-resolve the latest active version, refresh health and inventory, and revoke stale pending writes/reset write grants when the contract changes. | Present (partial). Discovery and registration are now usable through the main Tools UI, and credential persistence/least-privilege seeding are covered by backend tests. Still verify reconnect/revocation during concurrent runs, registry ownership lifecycle, and credential rotation across multiple owners. |
| Independent, proactive agent operation | Agent execution/orchestration, autonomy schedules, planning, and task tools | Present (partial). Prove an agent can independently analyze, plan, execute, verify, persist memory, and resume without relying on another agent. |
| Multitasking across research, engineering, business, finance, design, media, communications | Capability tool groups in `orchestrator.py`; financial, affiliate, media, GitHub, browser, email, and product modules | Present (partial). Audit each capability from user intent through permission, execution, artifact persistence, verification, and user-facing result. |
| Immutable agent execution configuration across queue, pause, resume and delegation | Each durable run checkpoint now stores a versioned, SHA-256 checked snapshot of every participant's task, model, prompt, token and research configuration plus shared workspace context. Resume restores only those execution fields; enabled state and parent identity are checked live, and provider credentials, connector grants and approvals remain live authorization inputs. | Present (partial). Unit tests cover canonical snapshots, tamper detection, exact participant matching, deep-copy isolation, queue-time database persistence, specialist inheritance, and live parent-revocation checks. Still demonstrate approval/credential-pause restart, dynamic child delegation, and concurrent agent edits end to end. |
| Analyze, evaluate, plan, strategize before actions | `AgentOrchestrator.invoke` validates the complete pre-action plan before research/tools; `AgentExecution.execution_plan` stores a versioned structured plan and acceptance criteria; run history and the UI expose it; the artifact survives terminal completion with the execution record | Present (partial). Planning is a pre-action runtime phase with a bounded kernel fallback; still prove coverage for every tool/action entry point, resumed/delegated execution, and reviewers. |
| Remember flow/session context and query history | `AgentMemoryEntry`, `WorkflowMemoryEntry`, memory retrieval and persistence | Present (partial). Verify bounded retention, retrieval relevance, session continuity, privacy, and correct treatment of untrusted recalled content. |
| Pass query, context, response, and memory to the next connected agent | `WorkflowHandoffEnvelope` persists version, producer, direct recipients, query, structured context, response, sanitized workflow memory, rendered compatibility payload, and privacy exclusions in the run checkpoint | Present (partial). Runtime validates producer/run/recipient provenance and sends envelopes only across configured incoming edges; still verify restart/resume, dynamic graph edits, fan-in, and privacy isolation end to end. |
| Independent and connected agents coexist | `WorkflowDiagram.connections`, stable topological execution, directed typed handoffs, and per-run `WorkflowExecutionSnapshot` with a digest over original agent IDs, edges, mode and delegation policy | Present (partial). A run retains its base graph after terminal completion; delegated child nodes/edges may extend but not rewrite the base graph. Still verify fan-in, concurrent canvas edits during running jobs, and end-to-end restart/resume. |
| Two ports per agent (input and output) | Agent canvas exposes a right-side output handle and left-side input handle; `WorkflowConnection` validates explicit ports; user-edited, auto-spawned, and parent-managed specialist edges are stored as output → input | Present (partial). A backfill normalizes existing saved edges and runtime tests cover specialist spawn/link paths. Still verify browser-to-database-to-run round-trip and graph snapshot behavior end to end. |
| Workflow-shared automatic child-agent spawning with bounded count | `WorkflowDiagram.auto_spawn_enabled`, per-run `allow_auto_spawn`, execution-boundary guard, durable parent relationship, 8 direct children/4 nesting levels/64 total workflow agents, per-child task and instructions, and bounded budget tools. Parent-created specialists can receive a durable contract of up to eight observable acceptance criteria, a requested deliverable format, and an optional child expense-recording ceiling in workspace currency. The kernel allocates the requested amount against the serialized workspace budget, records the allocating parent, and enforces the child's remaining allocation whenever a verified expense is recorded—even when the workspace budget is otherwise unlimited. The allocation and contract are persisted in the child's configuration/runtime snapshot and included in child instructions and parent synthesis. After execution, parents receive a no-tools synthesis pass over direct child assignments, contract criteria, statuses, and outcomes; a separate strict-JSON evaluation records each criterion as met/not_met/unverifiable with evidence in the aggregation record's existing `execution_plan` JSON. A parent may issue one bounded text-only correction pass for each child with not_met/unverifiable criteria; the attempt is reserved in the run checkpoint, the revision is recorded as its own execution phase, the parent synthesis is refreshed, and the revised deliverable is evaluated again. The revision path exposes no tools, preventing duplicate external writes. Missing or unsupported assessments fail closed to unverifiable, failed children cannot pass, and the parent aggregation remains partial until every contracted criterion is verified met. Nested teams are aggregated bottom-up and the roll-up is stored as an `AgentExecution` aggregation phase. | Present (partial). Tests cover recursive spawning, parent-model synthesis with assigned task/status/result context, nested deterministic roll-up, durable aggregation traces, successful bounded revision and re-assessment, and fail-closed unassessed criteria. Parent synthesis, acceptance assessment, and revision usage are separately metered; deterministic fallback preserves results when the parent model is unavailable. Still implement authorized tool-enabled artifact repair with idempotent action handling, parent-configurable revision limits beyond the current one-round cap, workflow-wide spawning policy across concurrent runs, automatic pre-dispatch cost reservation for arbitrary connected tools, cancellation propagation, and full recovery of interrupted synthesis/revision calls after process restart. |
| Unsupervised mode (default) | `RunCreate.operating_mode` and database/API model defaults are unsupervised; explicit run payloads retain the workflow's selected mode | Present (partial). Unsupervised remains the API/scheduled default. The primary interactive UI retains supervised as its system-primary default; verify both paths through end-to-end runs and terminal verification. |
| Supervised mode as primary ecosystem mode | Primary interactive UI defaults to supervised; persisted workflow mode is shared by all agents in a run; orchestrator reviewer and user-approval states exist | Present (partial). Existing diagrams retain supervised mode through migration; still verify every terminal path, reviewer failure, revision routing, and final user approval. |
| User disagreement routed to the correct responsible agent | `decide_run` validates reviewer-supplied agent IDs, persists user feedback with direct recipient IDs, expands recomputation to downstream dependents, and clears stale outputs/handoffs/envelopes only in that scope; invalid or ambiguous routing falls back to the full workflow | Present (partial). Runtime tests verify feedback reaches only selected agents; decision-endpoint tests verify targeted downstream recomputation, unaffected upstream preservation, and safe full-workflow fallback. Still prove the complete agent-review → user-decision → revision → re-review lifecycle under restart and concurrency. |

## Completed prior delivery sequence (eco36)

1. **Make workflow semantics explicit in the kernel.** Introduce a validated workflow execution contract: mode (default `unsupervised`), node identity, input/output ports, directed edges, and immutable run-time graph snapshot. Reject malformed or ambiguous edges before execution.
2. **Implement typed handoff envelopes.** Persist the upstream query, relevant context, response, and memory references as one versioned envelope. Deliver it to the immediate downstream agent only, with provenance and privacy labels. Make resume idempotent.
3. **Complete supervised review as a state machine.** Model agent review, approval/rejection, user review, user approval/rejection, revision routing, and final stop conditions as explicit durable states. A missing reviewer or unresolved rejection must never be treated as approval.
4. **Complete bounded delegation.** Make child-agent spawning a workflow-shared policy with hard limits, parent constraints, per-child task assignment, budget accounting, cancellation, and result aggregation.
5. **Operationalize the tool repository.** Provide a coherent connected-tool inventory and lifecycle with per-agent grants, least privilege, health/version metadata, revocation, and auditable use.
6. **Certify repository and memory boundaries.** Prove private, group, and workflow-wide isolation under concurrent access, handoffs, delegated execution, retries, and deletion.
7. **Prove end-to-end multitasking.** For each capability family, demonstrate plan → permission → action → artifact/result → independent verification → memory/handoff, including supervised approval where required.

## eco37 execution-consistency increment

1. Capture immutable run-time agent configuration and shared workspace context in
   each durable workflow checkpoint. Restore the captured task and instructions
   after queueing or a pause so later edits cannot silently redirect an active run.
2. Keep authorization live: require enabled participants and unchanged parent
   identity, and re-read provider availability, credentials, integration versions,
   per-agent grants, write permissions, and owner approvals on resume and dispatch.
3. Extend the participant snapshot when a parent creates a specialist, and preserve
   it through every pause, batch, dependency-skip, completion, and supervised-review
   checkpoint.
4. Add unit coverage for serialization, tampering, exact participant matching,
   mutable-object isolation, and parent identity. Keep full restart/concurrency
   certification visible as partial until end-to-end evidence exists.

## Definition of done

A requirement is complete only when:
- the behavior is implemented in the backend/kernel (not merely described in prompts or the frontend);
- authorization and privacy are enforced at the execution boundary;
- state survives process restart and supports safe retry/resume;
- positive, negative, cross-agent, and concurrency cases are covered;
- the end-to-end behavior is demonstrated with evidence; and
- the corresponding row above is updated from partial/not-certified to complete with links to implementation and validation evidence.

CI success alone is not requirement completion. This ledger must be updated as capabilities are implemented, and gaps must remain visible rather than being reported as complete.


## eco37 live PostgreSQL private-repository race

The backend CI suite now supplies an administrative PostgreSQL URL to a dedicated integration test. The test creates and drops its own temporary database, starts two independent SQLAlchemy sessions, leaves the first private-repository insert uncommitted, and proves the competing insert is blocked on a PostgreSQL lock before releasing the winner. The losing request must recover the exact winning repository after its savepoint rolls back, and its transaction must remain usable for a subsequent statement and commit. This demonstrates the unique-owner first-use race on PostgreSQL rather than relying only on a simulated `IntegrityError`. It does not certify broader private/shared repository access control or parent/child deletion and restructuring isolation.


## eco37 shared-repository membership freshness and revocation fencing

All non-list group/workspace repository operations now go through one authorization helper. It re-reads and locks the saved workflow diagram and enabled agent rows first, then locks and refreshes the repository row before evaluating group membership. This prevents a long-lived SQLAlchemy identity map from retaining a former direct-team member in the repository's JSON membership list and using that stale entry to read files. Repository discovery pages also use `populate_existing` so cached membership cannot disclose a repository after team reconfiguration.

The PostgreSQL integration test retains stale repository and WorkflowDiagram objects in independent sessions, changes team membership and saved-workflow membership in parent-managed transactions, and verifies direct authorization and paginated prompt-context listing deny the former member. It separately observes an administrator's saved-workflow membership update blocked on the workflow-row lock until an already-authorized repository write commits, then verifies the next operation is denied. Cross-group concurrent reconfiguration and full parent/child restructuring remain partial.


## eco37 autonomous parent-agent delegation synthesis

After all workflow participants complete, the kernel groups in-run specialists by
their durable `parent_agent_id` and performs a synthesis-only pass for each
parent. The parent receives the original workflow request, its assigned task,
its own pre-delegation output, and each direct specialist's assigned task,
execution status, and deliverable. The pass uses the parent's configured model
with no tools, so it cannot repeat side effects. Nested specialist teams are
synthesized bottom-up so an intermediate parent contributes its integrated
result to the parent above it.

Each synthesis is persisted as an `AgentExecution` record with
`phase='aggregation'`, its parent identity in the audit input, the synthesis
method, and completed/partial status. Usage is recorded against the parent and
run. If the parent model is unavailable, a deterministic report retains the
parent and all specialist outcomes. Any incomplete parent or child makes the
aggregation partial; it is not silently presented as a fully completed team
result. Top-level synthesis results replace raw terminal-child-only output in
the user-facing result, while independent workflow branches remain included.

Regression evidence is in
`backend/tests/test_orchestrator.py`:
`test_parent_synthesizes_specialist_assignments_and_results_without_tools`
and the recursive two-level specialist-spawn test. This is a feature increment,
not full bounded-delegation certification: workflow-wide concurrent spawning
policy, child budget ceilings, cancellation propagation, and process-restart
recovery of an in-progress synthesis remain outstanding.


## eco37 contract-driven specialist delegation

The specialist creation tool accepts optional `acceptance_criteria` (up to
eight distinct items, each 3–500 characters) and `deliverable_format` (up to
160 characters). The kernel normalizes and persists the versioned contract in
the specialist's existing JSON configuration, adds it to the specialist's
instructions, and includes it in the runtime snapshot without a database
migration. The parent synthesis context receives the contract with the child's
assignment and result, and explicitly evaluates every criterion against
supplied evidence as met, not met, or unverifiable.

Regression evidence:
- `test_specialist_delegation_contract_normalizes_and_bounds_acceptance_criteria`
- `test_specialists_spawned_by_agents_execute_recursively_in_the_same_run`
- `test_parent_synthesizes_specialist_assignments_and_results_without_tools`

This is a feature increment, not completion of the bounded-delegation
requirement. Automated child revision loops, enforceable delegated spend
ceilings, cancellation propagation, and full restart recovery remain partial.


## eco37 parent-assigned specialist expense ceilings

The specialist creation tool accepts optional `budget_limit` in the workspace
budget currency. The kernel allocates the amount through
`allocate_agent_budget` with the parent recorded as allocator, stores the
amount/currency in the child's versioned delegation contract, and includes
the limit in child instructions and parent synthesis. Allocation is performed
before linking/publishing the child; if the workspace ceiling cannot fund it,
the new child is removed rather than persisted without its requested limit.

Explicit per-agent allocations now constrain `record_budget_expense` even
when `EcosystemBudget.total_limit` is null. With a global ceiling configured,
both the child's remaining allocation and the remaining ecosystem budget are
enforced. This covers verified actual expenses entered in the ledger; it does
not claim automatic pre-dispatch pricing or cost reservation for arbitrary
provider and connected-tool writes. Those broader controls remain partial.

Regression evidence:
- `test_agent_specific_allocation_caps_expenses_without_global_budget_ceiling`
- `test_specialist_creation_assigns_parent_defined_expense_recording_ceiling`
- `test_specialist_budget_allocation_failure_does_not_leave_or_link_a_child`
- `test_specialists_spawned_by_agents_execute_recursively_in_the_same_run`
- `test_parent_synthesizes_specialist_assignments_and_results_without_tools`


## eco37 durable delegation acceptance assessment

Each parent aggregation now executes a separate no-tools evaluator for child
contracts. The strict JSON result is validated against exact child IDs and
criterion strings; unsupported statuses, absent/duplicate criteria, missing
evidence for met/not_met, failed child work, and malformed model output are
recorded as unverifiable. The result is persisted in
`AgentExecution.execution_plan` without a new database migration, separately
usage-metered, and rendered in the synthesis output. A parent aggregation
cannot report completed while any contracted criterion is not explicitly
evidence-backed as met.

Regression evidence:
- `test_specialists_spawned_by_agents_execute_recursively_in_the_same_run`
  covers unassessed criteria failing closed to unverifiable and partial.
- `test_parent_synthesizes_specialist_assignments_and_results_without_tools`
  covers a successful evidence-backed JSON assessment and durable persistence.

One bounded text-only parent-directed revision round is now supported for
not_met/unverifiable criteria, followed by a fresh evidence assessment. The
revision step and attempt reservation are persisted, and the revision pass has
no tools or external side effects. Tool-enabled artifact repair, additional
revision rounds, and recovery of an interrupted model call remain outstanding.


## eco37 bounded parent-directed specialist revision

The parent evaluator can return an actionable correction request for every
`not_met` or `unverifiable` criterion. The kernel permits one correction round
per specialist per run, supplies the prior deliverable and exact evidence gaps,
executes a text-only `complete()` pass without tools, persists a
`phase='revision'` trace and attempt reservation, regenerates parent synthesis,
and re-evaluates the revised deliverable. A revision attempt is not silently
replayed after a worker restart; the reserved state prevents duplicate retries.
The aggregation record carries revision history and only completes if the
subsequent assessment verifies all contracted criteria as met.

Regression evidence:
- `test_parent_runs_one_bounded_text_only_specialist_revision_and_reassesses`
  covers parent-issued correction, a single child revision, synthesis refresh,
  second acceptance assessment, and durable attempt metadata.
- `test_specialists_spawned_by_agents_execute_recursively_in_the_same_run`
  continues to cover fail-closed acceptance when the evaluator is unavailable.

Remaining delegation work: authorized tool-enabled artifact repair with
idempotent action handling, more than one revision round under an explicit
parent limit, and full restart recovery for an in-progress model request.

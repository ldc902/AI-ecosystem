# AI Ecosystem — project progress

**Updated:** 2026-12-21  
**Working branch:** eco41  
**Base branch:** main  
**Base commit:** 76a575c2c0617355c07776b4af11832d2d7c8ac3  
**Code commit validated by CI:** 127d4e46c584f7a07b629f217258a774d636ec54  
**Branch position before this documentation update:** 25 commits ahead of main, 0 behind

This document replaces the previous progress snapshot. It records the implementation state and the verification that has actually completed. The owner directive remains authoritative and unchanged.

## 1. Project goal and operating definition

The system is being built so that every agent is independently useful and general-purpose. A single agent must be able to accept and work toward any kind of user task, including a task that has no matching capability-domain label. Versatility means breadth of task scope; it does not mean that one agent must execute several unrelated tasks simultaneously.

Agent specializations, names, and workflow positions may guide emphasis, but they are not allowlists or capability ceilings. Work may be performed sequentially by one agent or divided among agents when a real dependency, distinct skill, review need, or parallel opportunity justifies it.

## 2. Implemented system and kernel foundations

The branch builds on the existing main-branch architecture and prior eco41 increments:

- A universal operating contract is supplied to agents irrespective of their display role or specialty. It directs each agent to own the requested outcome, work through an analyze/evaluate/plan/execute/verify loop, and inspect the full live capability inventory.
- Mandatory pre-action planning requires the goal, acceptance criteria, constraints, prerequisites, ordered strategy, risks and approval gates, and completion verification. A deterministic task-anchored fallback is used when model planning is absent or incomplete.
- Capability routing uses the current permission-filtered tools and connected-operation descriptions. The original user request remains part of the ranking signal when a model-generated work-unit objective is too generic or omits the actual deliverable.
- Agents can inspect tool schemas, discover appropriate MCP servers or public APIs when a capability is missing, connect where permitted, and use newly exposed operations in the same run. Discovery and connection do not themselves grant write authority.
- The orchestration kernel supports standalone agent execution, connected workflow handoffs, dependency-aware scheduling, bounded child-agent creation, durable execution checkpoints, resumable work, and failure/retry handling.
- Private agent memory and repositories remain distinct from shared workflow context and repositories. Downstream handoffs contain bounded, sanitized task/context/response information; private tool transcripts and private working memory are not broadcast to collaborators.
- Supervised workflows use independent review and wait for the user’s approval; unsupervised workflows use the configured execution mode while preserving current permissions and approval gates.
- Existing native operations cover broad work categories including research, software and GitHub work, data and finance analysis, media creation, and communications. Actual external actions remain dependent on configured providers, credentials, and per-agent grants.

## 3. New kernel increment: eight work units end to end

The task-planning kernel previously accepted and processed at most five numbered work units. For complex tasks, this could discard later deliverables even when the task plan itself described them. The limit is now a single explicit constant, MAX_TASK_PLAN_WORK_UNITS = 8, and the planning lifecycle consistently preserves up to eight units.

The current implementation now:

1. Validates two through eight sequential, substantive strategy steps. A ninth step is rejected; it is not silently truncated.
2. Retains all accepted steps in the structured strategy record and creates a work-unit record for each step.
3. Parses per-unit input, output, and acceptance-check contracts for all eight steps.
4. Validates explicit dependencies and references to earlier work-unit artifacts, and carries those prerequisites into the execution graph.
5. Routes every work unit against the live tool inventory, including suitable connected operations.
6. Includes every work unit in specialist-dispatch recommendations. The separate limit of at most five specialist assignments remains unchanged; it is an execution resource bound, not a task-plan truncation limit.
7. Preserves all eight units in the resumable work-progress ledger and in execution/progress rendering.

Regression coverage includes an eight-stage product-launch plan with explicit contracts and chained dependencies; it verifies the final work-08 unit survives structured planning, capability routing, checkpoint creation, and rendered execution guidance. The same test confirms a nine-step plan fails validation. A second regression confirms specialist-dispatch recommendations include work-01 through work-08.

## 4. Uncatalogued-task execution regression

A separate end-to-end scenario exercises an unfamiliar archive-search task that does not match a known capability-domain label. The agent searches a mocked MCP registry, connects to a matching service during the same run, sees the newly exposed operation in its current tool inventory, invokes the operation, and incorporates returned source-letter/page references into its result.

The test uses a simulated registry and service endpoint, not a live third-party provider. The connected operation is a conservative read-only search. It does not weaken the default no-write grant, and a mutating transcription action still requires owner authorization. Provider-supplied readOnlyHint metadata is not treated as sufficient authorization for unknown operations.

## 5. Owner requirement coverage

| Owner requirement | Current implementation / verification state |
|---|---|
| Every agent independently handles broad task types | Universal operating contract and role-agnostic execution path are in place. A single agent can act without requiring a child agent. |
| Proactive analysis, evaluation, planning, and strategy before action | Mandatory structured plan, validation, and deterministic fallback are implemented. Acceptance criteria are checked at the kernel boundary. |
| Work across familiar and unfamiliar tasks | Capability labels are non-exhaustive. Live inventory inspection, original-task-aware tool ranking, and same-run MCP discovery/connect/invoke are covered by regression tests. |
| Private memory and agent-owned repository | Agent-scoped memory and repository boundaries are implemented; concurrent production isolation remains a verification milestone. |
| Shared workflow and group context/repositories | Shared context and repository foundations exist. Handoffs are sanitized and participant-scoped; expanded concurrency acceptance testing remains. |
| Handoff of query, context, response, and memory | Structured handoff archives and downstream context injection are implemented; private transcripts and private memory stay isolated. |
| Child agents and bounded delegation | Child creation, run-scoped assignment, dependencies, and acceptance/revision handling exist. Specialist assignment limits remain enforced independently of work-unit count. |
| Independent and connected operation | Standalone invocation and connected workflow execution paths are implemented. |
| Parallel execution | Dependency-aware scheduling and parallel-ready waves are implemented; actual concurrency remains subject to declared dependencies and runtime limits. |
| Supervised and unsupervised operation | Both modes exist. Supervised review failure/retry and user-approval gates have regression coverage. |
| Permission and safety boundaries | Tool availability is permission-filtered; discovery does not grant authority; external writes remain subject to explicit intent, per-agent grants, budgets, and owner/user approvals. |

This table records implementation coverage, not a claim that every possible provider has been configured or every production deployment condition has been met.

## 6. Verification

**Current code head:** 127d4e46c584f7a07b629f217258a774d636ec54  
**GitHub Actions:** [Run #2545 — full backend validation](https://github.com/ldc902/AI-ecosystem/actions/runs/50697376435)

- Workflow conclusion: success.
- Full backend suite: **1,126 passed, 6 warnings in 57.73 seconds**.
- The two new regressions both passed: the eight-unit planning/routing/checkpoint/rendering test and the eight-unit specialist-dispatch test.
- SQLite migrations passed.
- PostgreSQL migrations passed twice.
- PostgreSQL recovery from a partially applied lease migration passed.
- Upgrade from the legacy 32-character version table passed.
- Component detection passed.
- Frontend/Next.js typecheck/build, browser smoke, and sandbox smoke jobs were skipped by changed-path detection because this increment changed backend files only. They were not run by this workflow.
- Tests were run by GitHub Actions; no claim is made that the suite was run locally in this editing session.

The earlier intermediate CI attempt identified a malformed parser guard; it was corrected before the successful run linked above. The final validated code head is the corrected commit shown above.

## 7. Remaining work before production operation

1. Add more end-to-end unfamiliar-task scenarios across document creation, media, engineering, research, and communication, while retaining explicit authorization for outbound writes.
2. Exercise multi-domain eight-unit tasks through pause/resume, retries, dependency failures, parallel-ready waves, delegated revision, independent review, and user approval.
3. Run concurrent acceptance tests for agent-private memory, private repositories, shared/group repositories, and sanitized handoff boundaries.
4. Test real configured providers in staging, including credential expiry, scope revocation, rate limits, ambiguous outcomes, replay-safe recovery, and owner approvals.
5. Complete operational monitoring, deployment, and recovery validation before claiming production readiness.

No production deployment or live third-party MCP integration was performed as part of this increment. A green backend suite verifies the current code path; it does not establish that provider credentials, staging integrations, all component smoke tests, or production operations are ready.

## 8. Source of truth

- Owner directive: [docs/direct-instructions-from-the-owner.md](direct-instructions-from-the-owner.md). Its content hash is unchanged between main and eco41.
- Current progress record: docs/PROGRESS.md.
- Branch comparison: [main...eco41](https://github.com/ldc902/AI-ecosystem/compare/main...eco41).
- Validated code workflow: [GitHub Actions run #2545](https://github.com/ldc902/AI-ecosystem/actions/runs/50697376435).

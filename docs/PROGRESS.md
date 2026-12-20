# Project progress — eco41

**Updated:** 2026-12-21 (Asia/Ho_Chi_Minh)  
**Base:** `main` at `76a575c2c0617355c07776b4af11832d2d7c8ac3`  
**Branch:** `eco41`  
**Branch head at this update:** `c2ea2c388d13acbf1933a0ac5650aead7107dbf7`  
**Scope:** autonomous agents, universal task versatility, kernel planning, and connected-agent execution

## Authority and scope

[direct-instructions-from-the-owner.md](./direct-instructions-from-the-owner.md) remains the authoritative, mandatory owner requirements document. It is preserved unchanged on this branch. The work recorded here expands the implementation; it does not rewrite or weaken the owner directive.

The owner clarified that “versatile” means **one agent can take on any kind of task**. It does not mean that one agent must execute multiple tasks simultaneously. This distinction is reflected in the universal execution contract and the tests.

Capability-domain names and agent profiles are routing/context hints only. They are not task allowlists, role boundaries, or capability ceilings. Real operational limits still apply: the agent can only use tools and services actually exposed to its run, with valid credentials, permissions, task intent, approval, and budget. The runtime must never fabricate an integration or bypass an approval boundary.

## Baseline reviewed

The existing code on `main` already provides a substantial system and kernel foundation:

- A universal operating contract shared by agents regardless of display name, specialty, profile, or workflow position.
- Mandatory no-tools pre-action analysis and planning, with deterministic fallback planning when model-based planning is unavailable.
- Structured plans, acceptance criteria, work units, dependencies, execution tracking, and verification.
- A live, permission-filtered inventory of built-in and connected MCP/OpenAPI operations.
- Capability-aware routing and proactive discovery paths for connected tools and public APIs.
- Per-agent private repositories and memory, session/workflow memory, and sanitized agent-to-agent context handoff.
- Independent workflow agents, connected downstream agents, bounded child-agent creation, dependency-aware scheduling, checkpoints, and resumable execution.
- Supervised review/approval and unsupervised workflow modes.
- Native integration paths spanning software/product work, GitHub, finance, media, and communications.

This baseline is present in the code; the completion of all production integrations and end-to-end operational proof is a separate milestone.

## Implemented on eco41

### Universal agent contract

`backend/app/universal_agent.py` now makes the following explicit for every agent:

- Accept and work toward any kind of user task, including unfamiliar or uncatalogued tasks.
- Do not infer the task scope from an agent's name, specialty, preset, or workflow position.
- Treat the capability catalogue as non-exhaustive routing metadata.
- For an uncatalogued task, inspect the complete exposed tool inventory and identify a practical path rather than rejecting the task because no label matched.
- Separate individual-agent versatility from workflow concurrency; sequential execution is valid, while parallel execution is scheduled separately when work-unit dependencies permit it.
- Follow a closed execution loop: choose a ready deliverable, inspect the selected operation's schema, act within permissions, evaluate the result, update the plan, verify acceptance checks, and report exact blockers.
- Analyze, evaluate, plan, and choose a strategy before taking action; do not confuse a plan or tool call with task completion.

An empty task is handled separately from a non-empty unknown task: the agent must recover task intent from context and must not invent a capability domain.

### Kernel planning and capability coverage

`backend/app/agent_planning.py` now audits required domains across the task goal, acceptance criteria, and strategy rather than relying only on the model's work-unit labels. When a plan omits a required domain, the kernel supplements routing metadata onto a relevant actionable work unit and records the coverage result, including required, covered, supplemented, and target work-unit information.

The deterministic fallback planner directs task-wide coverage to its dedicated execution unit rather than an unrelated planning or verification step. Its actionability vocabulary also recognizes work such as research, evaluation, connection, integration, preparation, writing, deployment, validation, and delivery.

These labels guide routing; they do not restrict what an agent can attempt, grant permissions, or imply that a matching tool is available.

### Connected agents and unknown-task routing

Regression coverage verifies that:
- A non-catalogued archive-transcription task remains valid and can match a connected operation using its live description.
- Discovery tools remain available when the task has no domain-specific catalogue route.
- A source agent and a connected downstream agent each receive the universal contract and their own live capability inventory in the actual model context.
- Multi-domain capabilities from the goal and acceptance criteria do not disappear when omitted from numbered strategy steps.
- Product deliverables are not automatically treated as business monetization; explicit monetization/revenue tasks still route to business/finance.
- Ordinary email content is not automatically treated as media creation.
- “Searchable” does not falsely classify as the action “search”.
- Empty task text and non-empty unclassified tasks receive different handling.

Relevant implementation and regression files:
- `backend/app/universal_agent.py`
- `backend/app/agent_planning.py`
- `backend/app/orchestrator.py`
- `backend/app/agent_core.py`
- `backend/tests/test_universal_agent.py`
- `backend/tests/test_agent_planning.py`
- `backend/tests/test_orchestrator.py`

### CI wiring

`.github/workflows/ci.yml` includes `eco41` in the branch push filter so code changes on this branch run the repository's existing CI workflow.

## Owner requirement coverage

| Owner requirement | Current foundation and eco41 status |
|---|---|
| Each agent operates independently and proactively | Independent invocation and workflow source agents exist. The kernel requires pre-action analysis/planning and injects a live tool inventory so agents can choose next actions proactively. |
| Each agent can take on any kind of task | Universal contract applies to every agent. Uncatalogued tasks remain valid; labels never define a task allowlist. The agent still needs an exposed tool or another feasible route to perform real external operations. |
| Analysis, evaluation, planning, strategy before action | Mandatory planning stage and deterministic fallback exist; coverage is tested across goal, acceptance criteria, and execution work units. |
| Build, research, business, monetize, design, create, code, integrate, document, communicate, and other task classes | The runtime combines a general-purpose executor, native operations, connected MCP/OpenAPI operations, and proactive discovery. Actual execution depends on which tools, services, credentials, and permissions are configured. |
| Private repository and memory per agent | Existing private repository and private/session memory foundations reviewed; isolation under production concurrency still needs broader end-to-end validation. |
| Shared workflow and group repositories | Existing shared-repository foundations reviewed; full concurrent multi-agent acceptance testing remains. |
| Connected-agent handoff of query, context, response, and memory | Existing sanitized context handoff and connected workflow foundations reviewed; extended integration test now checks universal contract and live inventory on source and downstream agents. |
| Automatic child agents with constraints | Existing bounded child-agent setup, parent/child relationship, and task/dependency contracts reviewed. Delegation remains conditional on usefulness and runtime configuration, not a prerequisite for every task. |
| Independent and connected operation | Existing standalone and connected-agent workflow support reviewed. |
| Parallel execution | Dependency-aware workflow scheduling exists; it is deliberately separate from individual-agent task versatility. |
| Supervised and unsupervised modes | Existing supervised review/approval and unsupervised completion modes reviewed. |

## Verification status

- Owner directive reviewed on `main` and `eco41`; unchanged.
- `eco41` branch base updated to the latest `main` commit recorded above.
- Regression tests added for universal task scope, unknown tasks, connected tools, multi-agent contract propagation, classification, and routing.
- CI run [#2535](https://github.com/ldc902/AI-ecosystem/actions/runs/50694295439) completed successfully for code head `c2ea2c388d13acbf1933a0ac5650aead7107dbf7`.
- The full backend suite passed: **1,123 passed, 6 warnings in 47.10 seconds**. No test failures remained.
- Component detection passed. SQLite migrations, repeated PostgreSQL migrations, PostgreSQL recovery from a partially applied lease migration, and upgrade from a legacy 32-character version table all passed.
- Next.js, browser, and isolated sandbox smoke jobs were skipped by the changed-path detector; this increment changed backend code, not those components.
- Tests were not run locally during this editing session.
- Frontend/browser/sandbox smoke jobs are skipped when the changed-path detector finds no relevant files.
- No production deployment or live credentialed third-party provider validation was performed.

A successful branch push or a green component-detection job alone is not proof of production readiness. Production readiness still requires successful full CI, configured integration credentials, staging end-to-end tests, isolation checks, approval-path validation, and operational monitoring.

## Next milestones

1. Complete a green full backend CI run for the current `eco41` head.
2. Add end-to-end acceptance tests in which a single agent independently handles representative catalogue-covered and uncatalogued tasks through actual configured tools, not just prompt construction or routing metadata.
3. Test long-running multi-domain work across pause/resume, retries, dependent and parallel work units, and supervised review.
4. Exercise private-memory isolation, shared/group repository boundaries, and sanitized handoffs under concurrent workflows.
5. Configure and test real integrations in staging, including credential expiry, permission denial, and approval-required side effects.
6. Move to production only after the owner requirements and safety/operational gates are demonstrated end to end.

# Project progress — eco41

**Updated:** 2026-12-21 (Asia/Ho_Chi_Minh)  
**Base:** `main` at `76a575c2c0617355c07776b4af11832d2d7c8ac3`  
**Code head validated by CI:** `872b85c07a095d7a1e21c143808d368f7b2af9ba`  
**Branch:** `eco41`  
**Current focus:** independent agent autonomy, unrestricted task scope, and real kernel/tool-loop execution for uncatalogued tasks

## Authority and interpretation

[direct-instructions-from-the-owner.md](./direct-instructions-from-the-owner.md) is the authoritative and mandatory requirements document. It is preserved unchanged. Its blob SHA on both `main` and `eco41` is `a200ce9fef6094dae9099d03ca6a600db0ea0318`.

The owner clarified that agent versatility means **one individual agent can take on any kind of task**. It is not a requirement that one agent execute multiple tasks simultaneously. Agent versatility, concurrent work-unit scheduling, and agent-to-agent collaboration are separate concerns.

The universal agent contract treats role names, profiles, specialties, and capability-domain labels as non-restrictive guidance. An uncatalogued task remains a valid task. The agent should inspect the tools exposed to its run, evaluate a practical execution path, discover an appropriate integration when needed, and continue through evidence-backed completion.

This is a universal task-scope requirement, not a claim that every external capability is already installed. Real operations still require an available operation, valid credentials, the appropriate per-agent grant, task intent, approval where required, and an allowed budget. Discovery or a broad user goal must never be used to bypass those controls.

## Main-branch baseline reviewed

The current `main` tree already contains a substantial system/kernel foundation:

- A universal agent execution contract shared across agent profiles.
- Mandatory pre-action analysis, evaluation, planning, and strategy, including a deterministic kernel fallback if model planning is unavailable.
- Structured plans, acceptance criteria, work units, dependency graphs, and progress tracking.
- Permission-filtered inventories of native and connected MCP/OpenAPI operations.
- Tool discovery and service-connection workflows.
- Agent-local private repositories and memory, session/workflow memory, and sanitized context handoffs.
- Standalone agents and connected workflow agents, bounded child-agent creation, parallel-ready scheduling, checkpoints, and resumable execution.
- Supervised review/approval and unsupervised workflow modes.
- Native operation paths across software/product engineering, GitHub, finance, media, and communications.

These are code foundations, not a declaration that all possible third-party integrations are configured or that the system is production-ready.

At the time of this review, `main/docs` contains the owner directive only. The previous progress report existed on `eco41`; this file replaces its contents with the current progress snapshot. No owner document was deleted or modified.

## Work implemented on eco41

### 1. Universal task scope for every agent

`backend/app/universal_agent.py` defines a general-purpose contract for all agents, regardless of name, profile, specialty, or workflow position. It directs an agent to:

- Accept and work toward any kind of user task, including unfamiliar or uncatalogued requests.
- Analyze the requested end state and context, evaluate feasibility, alternatives, effort, dependencies, and risks, then plan deliverables and acceptance checks before acting.
- Inspect its complete exposed capability inventory rather than treating domain labels as an allowlist.
- Choose a suitable operation, inspect its schema, act within the current authorization boundary, interpret the real result, update the remaining work, and verify acceptance criteria.
- Continue safe work when one work unit is blocked, and distinguish completed, partially completed, and blocked outcomes.
- Use sequential execution where appropriate; parallel execution remains a separate scheduling decision based on work-unit dependencies.

An empty task is treated differently from a non-empty unknown task. Empty input requires recovery of the intended request from context; an unknown but meaningful request is valid and triggers capability discovery.

### 2. Kernel planning and capability coverage

`backend/app/agent_planning.py` audits the requested goal, acceptance criteria, and strategy for capability domains. If a model-generated plan omits a task capability from its work-unit labels, the kernel records the missing coverage and supplements routing metadata on an actionable unit.

The coverage record includes required, covered, supplemented, and uncovered domains and the selected work-unit identifier. The deterministic fallback planner directs task-wide coverage to its dedicated execution unit instead of an unrelated planning or verification step.

These labels influence discovery and ranking only. They do not limit the kinds of tasks an agent may attempt, grant access, or imply that a matching service exists.

### 3. Original-task-aware tool routing

A further kernel gap was found: a generated work-unit objective can be generic and omit the concrete user request. Ranking tools only against that objective can hide an otherwise suitable connected operation.

The route builder now accepts the original task text, and the orchestrator passes the current agent prompt when refreshing live capability context. Tool ranking considers both the full request and the work-unit objective, inputs, deliverables, and acceptance checks.

This allows an operation for an unfamiliar task to surface as a recommended connected candidate even when no capability-domain catalogue label matches.

### 4. End-to-end uncatalogued-task execution

`backend/tests/test_agent_planning.py` adds coverage for a generic execution work unit whose original task is an unfamiliar handwritten-family-archive request. The task has no catalogue domain, but a connected tool whose description matches the request is ranked as the recommended operation.

`backend/tests/test_orchestrator.py` now exercises the complete discovery path with an uncatalogued archive-search request:

1. The agent receives the original task and an initial inventory without the remote operation.
2. It searches for an appropriate MCP service.
3. It connects the discovered service during the same run.
4. The newly exposed operation appears in the live capability inventory and is ranked using the original task, despite the absence of a catalogue route.
5. The agent invokes the dynamic MCP operation and incorporates its returned source references into the final result.

The e2e fixture uses a mocked registry and service endpoint. It verifies the orchestration and permission-filtering path; it is not a live test against a production third-party provider.

The operation in this scenario is deliberately a conservative read-only search operation. A separate attempted transcription operation was correctly paused for owner permission because unknown/mutating MCP operations are not made safe merely by a provider-supplied `readOnlyHint`. The default per-agent no-write grant remains intact. The test does not weaken or bypass that control.

### 5. Additional classification and routing regressions

The branch also tests that:

- Product deliverables are not automatically misclassified as business monetization, while explicit monetization/revenue work still routes to business/finance.
- Ordinary email content is not automatically treated as media creation.
- “Searchable” is not confused with the action “search”.
- Empty task text and non-empty unclassified requests receive different guidance.
- The universal contract and live capability inventory are injected for both source and connected downstream agents.
- Goal-level capabilities do not disappear when numbered work-unit labels are incomplete.

## Owner requirement coverage

| Owner requirement | Current implementation status |
|---|---|
| Each agent operates independently and proactively | Standalone invocation and independent workflow source agents exist. Agents receive the current task, pre-action planning guidance, and a live permission-filtered tool inventory. |
| Each agent can take on any kind of task | The same universal contract applies to every agent. Uncatalogued tasks remain valid; original-task-aware ranking can surface matching connected operations without a catalogue label. End-to-end simulated MCP coverage now exercises discovery, connection, invocation, and result handling. |
| Analysis, evaluation, planning, and strategy before action | Mandatory pre-action planning, acceptance criteria, and deterministic fallback are present. Capability coverage is audited against the full task. |
| Broad work types: research, investment, monetization, engineering, design, creation, integration, communication, etc. | General-purpose execution, native operations, live connected-tool discovery, and task-aware ranking provide the routing foundation. Actual external execution depends on configured operations and authorization. |
| Private repository and agent memory | Existing agent-local repository and private/session-memory foundations were reviewed. Isolation under real concurrent production workloads remains a verification milestone. |
| Shared workflow and group repositories | Existing shared-repository foundations were reviewed. Extended concurrent group-access acceptance testing remains. |
| Handoff of query, context, response, and memory | Existing sanitized context-handoff machinery is retained. The connected-agent regression verifies universal contract and live inventory injection across source and downstream agents. |
| Automatic child agents with bounded constraints | Existing child-agent creation, parent/child assignments, and dependency constraints remain. Delegation is used when useful and configured; it is not a prerequisite for an agent to act independently. |
| Independent and connected operation modes | Existing standalone and connected workflow paths are retained. |
| Parallel execution | Existing dependency-aware workflow scheduling remains separate from individual-agent task versatility. |
| Supervised and unsupervised modes | Existing workflow modes and review/approval machinery remain in place. |

## Verification

- Owner directive reviewed on `main` and `eco41`; the file is unchanged.
- `eco41` is based on `main` SHA `76a575c2c0617355c07776b4af11832d2d7c8ac3` and was 21 commits ahead, 0 behind, before this documentation update.
- Code validation: [GitHub Actions run #2541](https://github.com/ldc902/AI-ecosystem/actions/runs/50695959501) completed successfully for code head `872b85c07a095d7a1e21c143808d368f7b2af9ba`.
- Full backend suite: **1,124 passed, 6 warnings in 44.79 seconds**; no test failures.
- SQLite migration, repeated PostgreSQL migration, PostgreSQL recovery from a partially applied lease migration, and upgrade from a legacy 32-character version table all passed.
- Component detection passed. Frontend/Next.js, browser, and isolated sandbox smoke jobs were skipped by changed-path detection because this code increment changed backend files only.
- Tests were not run locally during this editing session.
- The end-to-end MCP registry/service is a test fixture, not a live external provider integration. No production deployment was performed.

The green backend suite verifies the current increment; it does not prove that every imaginable service is installed or that all production integrations are configured. Staging provider tests, configured credentials, concurrency/isolation validation, approval-path testing, and operational monitoring remain prerequisites for production readiness.

## Next milestones

1. Add further end-to-end cases for unfamiliar creation, document, media, and communication tasks, preserving real approval requirements for external writes.
2. Exercise multi-domain plans through pause/resume, retries, dependent work units, parallel-ready waves, and supervised review.
3. Validate private-memory isolation, private/shared/group repository boundaries, and sanitized handoffs under concurrent workflows.
4. Test configured providers in staging, including credential expiry, permission revocation, owner approvals, and replay-safe recovery.
5. Move to production only after the mandatory owner requirements and safety/operational controls are demonstrated end to end.

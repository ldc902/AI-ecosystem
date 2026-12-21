# eco44 project progress

**Updated:** 2026-12-21  
**Active branch:** `eco44`  
**Base branch:** `main`  
**Base revision:** `e477b07e61f01a6cfeea2e37b9cec3daf1464112`  
**Latest code-bearing revision reviewed:** `5358d3311928ab1cd8335767cb3ea9e82a2c57ce`

This is the single current progress record for the `eco44` branch. The mandatory [owner directive](direct-instructions-from-the-owner.md) remains authoritative and is preserved unchanged. Historical implementation details remain auditable through Git commit history rather than duplicated progress documents.

## Current assessment

The repository has a substantial self-hosted multi-agent application foundation and is suitable for continued integration testing and controlled deployment preparation. It is **not yet verified as production-ready or as a self-sufficient large-scale operation**. Real operation still depends on operator-configured model providers, credentials, connected services, deployment infrastructure, and end-to-end validation.

The branch is based directly on the `main` revision shown above and had **zero commits behind `main`** at the latest comparison. Its ahead count changes whenever code or documentation is committed; GitHub's branch comparison is the live source for that count. The existing [pull request #86](https://github.com/ldc902/AI-ecosystem/pull/86) remains open as a draft and has not been merged.

## Owner-requirement coverage

| Requirement | Implementation evidence | Assessment |
|---|---|---|
| Private repository per agent | Agent-scoped repositories, owner uniqueness, automatic provisioning, and authorized agent repository operations | Implemented in application logic; populated-deployment validation remains |
| Shared data repositories | Group, workspace, user-shared, and ecosystem scopes with membership/authorization and file versioning | Implemented in application logic |
| Connected-tools repository | MCP/OpenAPI integration inventory, tool catalog, encrypted credentials, health state, and per-agent access grants | Implemented in application logic; live external connections require configuration |
| Independent and connected agents | Independent agent runs and directed workflows with input/output connections, dependency ordering, and upstream handoffs | Implemented in application logic |
| General-purpose agents | Shared universal execution contract, capability routing, provider abstraction, tool discovery, and native/MCP/OpenAPI integrations | Framework implemented; effective capabilities depend on configured models and tools |
| Analyze, plan, strategize, execute, verify | Structured task planning, acceptance criteria, execution, post-run verification, and independent review | Implemented in the runtime |
| Persistent context and memory | Agent-private and workflow memory, sessions, run history, handoff envelopes, checkpoints, and recovery state | Implemented in application logic |
| Downstream context propagation | Workflow handoffs carry upstream outputs/context and workflow memory | Implemented; validate with real multi-agent workflows |
| Bounded parent/child delegation | Parent-created child agents, per-child task contracts, dependency ordering, bounded parallel waves, and runtime limits | Implemented in application logic |
| Supervised and unsupervised modes | Unsupervised default; supervised independent review, user approval, and feedback/revision routing | Implemented in application logic |
| Monetization-oriented workflows | Evidence-backed income discovery/assessment, owner checkpoints for consequential actions, invoice lifecycle, signed payout events, and a reconciled income ledger | Core lifecycle implemented; live provider and money-flow validation remains |
| No unapproved capability restrictions | Capability labels are guidance rather than task-domain allowlists; no new task-domain restrictions are introduced by this update | Preserved; owner approval remains required for capability-boundary changes |

## Kernel and agent runtime

The current kernel provides:

- A common agent execution contract covering interpretation, evaluation, planning, strategy, execution, verification, memory, and reporting.
- Independent agent execution and directed multi-agent workflows, including dependency-aware handoffs.
- Parent/child delegation with explicit child queries and acceptance criteria, bounded concurrency, and workflow-level limits.
- Durable private and shared memory, workflow sessions, run history, checkpoints, worker leases, and retry/recovery controls.
- Supervised review and approval/revision handling, including recovery when the reviewer temporarily fails without re-running completed work.
- Per-agent authorization for connected tools and repository operations; tool discovery does not itself grant permission.
- Task-specific acceptance criteria, structured reviewer-output repair, task-specific execution planning, and bounded specialist revision/re-review auditing.
- A metadata-only operational readiness endpoint that reports schema/database state and configuration counts without exposing credentials, prompts, integration URLs, or repository contents.

### Latest implementation and CI improvement

The latest runtime optimization introduces `task_plan_token_budget` and applies it to the mandatory pre-action planner call:

- Very short, simple, unclassified prompts use a 512-token planning ceiling.
- Short, straightforward tasks in one recognized capability domain use a 768-token ceiling.
- Income-related tasks, multi-domain tasks, structured or multi-line briefs, longer tasks, and other cases retain the configured 1,024–1,536-token ceiling.

Every task still passes through the planner and the kernel's existing required-section validation. The change reduces avoidable planning output on small local-model requests without bypassing analysis, evaluation, planning, strategy, or verification. Three regression tests cover the budget tiers and configured ceiling. No capability-domain allowlist, agent-role restriction, tool permission, or external-action approval rule was changed.

The readiness hardening also remains in place: `execution_ready` is withheld unless provider credential integrity was checked and no unreadable preloaded credentials were found. A regression test covers the unknown-integrity case.

The earlier CI path-filter change adds `backend/app/sandbox.py` to the isolated sandbox smoke-test filter, so future changes to that integration select its container smoke test. That CI change does not alter runtime behavior or agent permissions.

## Platform and deployment architecture

The project uses FastAPI, SQLAlchemy async persistence, Alembic migrations, PostgreSQL, Next.js, and Docker Compose. LiteLLM provides multi-provider model access. MCP and OpenAPI provide the connected-tool ecosystem. Browser and isolated sandbox workers are separate services.

LangGraph, Dify, n8n, and hosted agent platforms remain candidates for targeted integration, not dependencies claimed to be active. Any replacement of a subsystem should first demonstrate parity for persistence, supervised approval, per-agent permissions, tenant isolation, and commercial licensing.

## Verification state

The latest application-code and test revision, `5358d3311928ab1cd8335767cb3ea9e82a2c57ce`, passed both GitHub Actions workflows:

- [Push validation 50726995616](https://github.com/ldc902/AI-ecosystem/actions/runs/50726995616) — **1,154 backend tests passed, 6 warnings**, in 64.97 seconds.
- [Pull-request validation 50726999490](https://github.com/ldc902/AI-ecosystem/actions/runs/50726999490) — **1,154 backend tests passed, 6 warnings**, in 44.48 seconds. Frontend type-check, Next.js production build, server/API rewrite smoke test, standalone Docker image build, and Docker container/API-proxy smoke test also passed.
- Both workflows passed SQLite migrations, repeated PostgreSQL migrations, PostgreSQL recovery from a partially applied lease migration, and PostgreSQL upgrade from a legacy 32-character version table.
- Isolated public-browser and sandbox-container smoke jobs were skipped because their worker/integration paths were not changed in this code diff. The CI filter includes `backend/app/sandbox.py` so future edits to that integration select the isolated sandbox test.
- The earlier application and CI checks remain auditable in GitHub Actions history, including [backend validation 50724663615](https://github.com/ldc902/AI-ecosystem/actions/runs/50724663615).
- No local container deployment, live external-provider inference, live OAuth connection, or real-money payout test is claimed by this progress record.

A green readiness `status` indicates database/schema readiness only. `execution_ready` additionally requires at least one enabled agent with a configured matching model provider and successful decryption of every provider credential preloaded by normal workflows. Partial model-provider coverage and private-repository coverage are reported separately; the readiness report does not claim that every enabled agent is runnable. The credential check proves stored Fernet decryptability, not that a remote provider accepts the key or that inference succeeds.

A green readiness `status` indicates database/schema readiness only. `execution_ready` additionally requires at least one enabled agent with a configured matching model provider and successful decryption of every provider credential preloaded by normal workflows. Partial model-provider coverage and private-repository coverage are reported separately; the readiness report does not claim that every enabled agent is runnable. The credential check proves stored Fernet decryptability, not that a remote provider accepts the key or that inference succeeds.

## Production blockers and next work

1. Configure at least one real model provider (or a reachable local Ollama service), plus the OAuth applications and tools required by each intended workflow.
2. Explicitly run browser and isolated-sandbox smoke tests; the latest path-filtered validation skipped both runtime paths.
3. Deploy to a controlled environment with production secrets, HTTPS/reverse proxy, exact CORS origins, backups and restore drills, observability, retention policy, and resource/cost limits.
4. Exercise independent execution, multi-agent handoffs, agent/group/workspace repository isolation, bounded child-agent creation, supervised review/revision, and checkpoint recovery against a real PostgreSQL deployment.
5. Verify live OAuth/API permissions, external-write approval gates, recurring schedules, signed payout webhooks, invoice reconciliation, and provider sandbox flows.
6. Complete tenant-isolation, security, load, disaster-recovery, abuse, and cost testing before enabling customer-facing multi-tenant operation or claiming production-scale autonomy.

## Documentation hygiene

The `docs/` directory contains exactly two files: this current progress record and `direct-instructions-from-the-owner.md`. The superseded `docs/current-project-state.md` record had already been removed in an earlier `eco44` commit. No other prior progress documents or records remained to delete. The owner directive is retained verbatim because it is the governing mandatory specification.

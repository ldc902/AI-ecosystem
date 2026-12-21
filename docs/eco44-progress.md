# eco44 project progress

**Updated:** 2026-12-21  
**Active branch:** `eco44`  
**Base branch:** `main`  
**Base revision:** `e477b07e61f01a6cfeea2e37b9cec3daf1464112`  
**Latest code-bearing revision reviewed:** `9e1b08a6bf0e378f4053a6d51d9dcb3090bfc5dd`  
**Latest fully validated branch revision:** `310f0f94e5f5a0f88994ada5807d12ddbbd20fd3`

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

The runtime optimization introduces `task_plan_token_budget` and applies it to the mandatory pre-action planner call:

- Very short, simple, unclassified prompts use a 512-token planning ceiling.
- Short, straightforward tasks in one recognized capability domain use a 768-token ceiling.
- Income-related tasks, multi-domain tasks, structured or multi-line briefs, longer tasks, and other cases retain the configured 1,024–1,536-token ceiling.

Every task still passes through the planner and the kernel's existing required-section validation. The change reduces avoidable planning output on small local-model requests without bypassing analysis, evaluation, planning, strategy, or verification. Three selector-level regression tests cover the budget tiers and configured ceiling. An orchestration-level integration test additionally verifies that the actual runtime passes the expected 512/768/1,200-token budgets to the planner for simple, creative, multi-domain, and income-related tasks. No capability-domain allowlist, agent-role restriction, tool permission, or external-action approval rule was changed.

The readiness hardening also remains in place: `execution_ready` is withheld unless provider credential integrity was checked and no unreadable preloaded credentials were found. A regression test covers the unknown-integrity case.

The CI path filters run isolated public-browser and sandbox-container smoke tests when changes touch their worker code or tests, the core orchestration/model/tool execution paths (`backend/app/orchestrator.py`, `backend/app/llm.py`, and `backend/app/tooling.py`), or `backend/tests/test_orchestrator.py`. Changes to `.github/workflows/ci.yml` itself also select both isolation suites, so the filter logic is exercised when it is modified. The sandbox adapter path `backend/app/sandbox.py` remains covered. This expands regression coverage without changing agent capabilities, permissions, or service runtime behavior.

### Explicit live model-provider preflight

Added `backend/app/provider_preflight.py` and five regression tests. An operator can explicitly test one enabled agent's selected model using:

```bash
docker compose exec backend python -m app.provider_preflight --agent-id YOUR_AGENT_ID
```

The command:

- Selects the requested enabled agent and only its matching enabled model provider; without `--agent-id`, it chooses the first enabled agent with a matching provider.
- Decrypts only that provider's saved credential. Ollama may omit an API key but must have an API base URL.
- Sends exactly one small, tool-free completion request with a 32-token output ceiling. It does not invoke integrations, initiate external writes, or change agent/workflow records.
- Returns safe status metadata (including the selected model/provider and latency on success) rather than the raw provider response or credential.
- Fails closed for missing/disabled agents, missing providers, unreadable credentials, missing Ollama configuration, empty responses, and inference errors.

A real provider may apply its normal usage charge for the one request. A successful result verifies only that the selected model completed one request; it does not establish that all agents, connected tools, multi-agent workflows, OAuth, payout flows, or deployment controls are working. The normal `GET /api/v1/readiness` route remains a configuration and credential-decryptability diagnostic and does not perform live inference.

### Qwen3 local inference correction

Live diagnostics confirmed that the configured Ollama endpoint was reachable and the requested Qwen3 model was installed. The native Ollama chat endpoint completed successfully, while the OpenAI-compatible completion returned an empty visible message when Qwen3 thinking mode was left enabled. The ordinary text-completion path now explicitly sends `think=false` for Ollama Qwen3 models, matching the already-established tool-capable completion path. A regression test verifies that the ordinary completion path forwards this setting with a small 32-token budget. The operator subsequently updated and rebuilt the backend image and reported a successful live preflight for agent `decision maker3` (agent ID `0af13a18-7b6e-463f-bbbf-d1954cba7cf9`), model `ollama/qwen3:1.7b`: `status=passed`, `code=provider_inference_succeeded`, `marker_confirmed=true`, and `latency_ms=39902`. This is concrete evidence that this one agent/model completed a real inference through the application's provider path. The approximately 40-second latency remains a performance concern to investigate. No multi-agent, all-agent, tool-execution, external-service, payout, or production-readiness result is implied.

## Platform and deployment architecture

The project uses FastAPI, SQLAlchemy async persistence, Alembic migrations, PostgreSQL, Next.js, and Docker Compose. LiteLLM provides multi-provider model access. MCP and OpenAPI provide the connected-tool ecosystem. Browser and isolated sandbox workers are separate services.

LangGraph, Dify, n8n, and hosted agent platforms remain candidates for targeted integration, not dependencies claimed to be active. Any replacement of a subsystem should first demonstrate parity for persistence, supervised approval, per-agent permissions, tenant isolation, and commercial licensing.

## Verification state

The latest fully validated branch revision, `310f0f94e5f5a0f88994ada5807d12ddbbd20fd3`, passed both GitHub Actions workflows:

- [Push validation 50729910784](https://github.com/ldc902/AI-ecosystem/actions/runs/50729910784) — **1,160 backend tests passed, 6 warnings**, in 62.27 seconds. SQLite and PostgreSQL migration/recovery checks passed. The frontend, browser, and sandbox suites were skipped by the push path filters because the latest change was limited to the backend preflight and its tests.
- [Pull-request validation 50729915419](https://github.com/ldc902/AI-ecosystem/actions/runs/50729915419) — **1,160 backend tests passed, 6 warnings**, in 64.17 seconds. SQLite and PostgreSQL migration/recovery checks passed. Frontend type-check, Next.js production build, standalone Docker image build, and Docker container/API-proxy smoke test passed. The isolated browser test verified DNS-pinned public browsing through the egress proxy with direct browser egress blocked. The isolated sandbox test verified a non-root worker that cannot escalate privileges, inspect the job queue, or use direct external networking.
- All five new provider-preflight tests passed, covering a successful single inference request with no data writes, Ollama without an API key, unreadable credentials, safe handling of provider errors, and missing/disabled agent/provider configuration.
- The earlier runtime and CI-filter revision, `6ca1ad143cd04e20512b1d6acc9daa1618ce4ede`, also passed [push validation 50728216266](https://github.com/ldc902/AI-ecosystem/actions/runs/50728216266) and [PR validation 50728222356](https://github.com/ldc902/AI-ecosystem/actions/runs/50728222356), with 1,155 backend tests and six warnings in each run.
- No local production deployment, successful live provider-preflight invocation using an operator's real credentials, live OAuth connection, or real-money payout test is claimed by this progress record.

A green readiness `status` indicates database/schema readiness only. `execution_ready` additionally requires at least one enabled agent with a configured matching model provider and successful decryption of every provider credential preloaded by normal workflows. Partial model-provider coverage and private-repository coverage are reported separately; the readiness report does not claim that every enabled agent is runnable. The credential check proves stored Fernet decryptability, not that a remote provider accepts the key or that inference succeeds. The new explicit provider-preflight command can perform a single real inference when an operator runs it, but that live invocation remains outstanding.

## Production blockers and next work

1. Run the new provider preflight with a real configured agent/model and record the actual result; then validate multiple agents and the real tools required by intended workflows.
2. Configure OAuth applications and connected services needed for real workflows, and verify their live scopes, credentials, health, and permission boundaries.
3. Deploy to a controlled environment with production secrets, HTTPS/reverse proxy, exact CORS origins, backups and restore drills, observability, retention policy, and resource/cost limits.
4. Exercise independent execution, multi-agent handoffs, agent/group/workspace repository isolation, bounded child-agent creation, supervised review/revision, and checkpoint recovery against a real PostgreSQL deployment.
5. Verify external-write approval gates, recurring schedules, signed payout webhooks, invoice reconciliation, and payment-provider sandbox flows; reconcile a real test payout before claiming money-flow readiness.
6. Complete tenant-isolation, security, load, disaster-recovery, abuse, and cost testing before enabling customer-facing multi-tenant operation or claiming production-scale autonomy.
7. Continue exercising browser and sandbox paths as they change; the expanded CI filters now run both isolation suites for orchestration, model/tool execution, orchestration tests, and CI workflow changes.

## Documentation hygiene

The `docs/` directory contains exactly two files: this current progress record and `direct-instructions-from-the-owner.md`. The superseded `docs/current-project-state.md` record had already been removed in an earlier `eco44` commit. No other prior progress documents or records remained to delete. The owner directive is retained verbatim because it is the governing mandatory specification.

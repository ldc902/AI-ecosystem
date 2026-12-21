# eco44 project progress

**Updated:** 2026-12-21  
**Active branch:** `eco44`  
**Base branch:** `main`  
**Base revision:** `e477b07e61f01a6cfeea2e37b9cec3daf1464112`  
**Latest code-bearing revision reviewed:** `09bbfe2b81ac29d004324b1cc7ae87ee361750ce`  
**Latest fully validated code revision:** `09bbfe2b81ac29d004324b1cc7ae87ee361750ce` (full pull-request CI passed, including backend, frontend, browser, and sandbox validation)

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

Added `backend/app/provider_preflight.py` and eight regression tests. An operator can explicitly test one enabled agent's selected model using:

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

### Repeatable provider latency benchmark

The provider preflight now also supports a bounded repeated benchmark while preserving the original one-request command as the default:

```bash
docker compose exec backend python -m app.provider_preflight --agent-id YOUR_AGENT_ID --warmup-runs 1 --runs 5
```

- `--warmup-runs` accepts 0–5 requests; warm-up latencies are reported separately and excluded from measured statistics.
- `--runs` accepts 1–20 measured requests and reports each latency plus minimum, median, nearest-rank p95, and maximum.
- The command reuses the selected model/provider and stops at the first failed request. It returns safe metadata only; it does not expose credentials or raw model output and does not write to agent or workflow records.
- Every warm-up and measured iteration is a real provider request and may incur normal provider usage charges. Run counts are bounded to prevent accidental large batches.
- Warm-up separation is not a guarantee of a true cold-start test: the command does not unload or restart the model. Use controlled server/model restart conditions separately when comparing cold starts. Timing covers the provider inference call, not the full analyze/plan/execute/verify task path.

Three additional regression tests verify multi-sample statistics and no database writes, immediate stop on a failed warm-up request, and the run-count bounds.

### Blocked and uncertain tool-result accounting

A review of the orchestration result classifier found that the runtime recognized explicit errors, failed HTTP responses, conflicts, and timeouts, but did not consistently treat structured `blocked` and other non-dispatched/uncertain outcomes as unsuccessful work. This could allow an action that was correctly stopped by a permission or task-intent gate to be counted as completed even though the requested external operation had not occurred.

The kernel now centralizes this classification in `_tool_result_indicates_failure` and applies it to the normal tool-result path. In addition to the existing error, `isError`, `success=false`, and non-2xx status handling, it recognizes `blocked`, `denied`, `rejected`, `not_dispatched`, `outcome_unknown`, `cancelled`, `unavailable`, and `attempt_limit_reached`. Legitimate result states such as `created`, `scheduled`, `diagnosed`, `already_scheduled`, `duplicate_suppressed`, `truncated`, and `not_found` are not automatically treated as failures.

The regression suite checks both groups of statuses. It also corrects the expected task outcome for cases where a requested operation is properly blocked but remains unfinished: merging a pull request while required CI is failing, sending an email to an address found only in external context, and publishing to a repository not explicitly authorized by the user. The tests assert a partial run/execution status while retaining the safety assertions that the external side effect was not performed. No permission, approval, or task-intent gate was loosened; this change makes completion reporting match the actual operation outcome.

### Qwen3 local inference correction and prompt optimization

Live diagnostics confirmed that the configured Ollama endpoint was reachable and the requested Qwen3 model was installed. The native Ollama chat endpoint completed successfully, while the OpenAI-compatible completion returned an empty visible message when Qwen3 thinking mode was left enabled. The ordinary text-completion path explicitly sends `think=false` for Ollama Qwen3 models, matching the tool-capable completion path. The operator updated and rebuilt the backend image and reported a successful live preflight for agent `decision maker3` (agent ID `0af13a18-7b6e-463f-bbbf-d1954cba7cf9`), model `ollama/qwen3:1.7b`: `status=passed`, `code=provider_inference_succeeded`, `marker_confirmed=true`, and `latency_ms=39902`. This confirms one real inference through the application's provider path; it is not evidence of a full agent task or all-agent operation.

The latest code optimization addresses an additional avoidable latency source: ordinary Qwen3 text requests previously included the full global autonomy and collaboration policies (more than 30,000 characters of shared policy text) even though the Qwen3 tool-enabled path already used a compact kernel prompt. For Ollama models whose name starts with `qwen3`, the no-tools text path now uses a bounded system prompt of at most 4,800 characters. It preserves the canonical kernel policy, condensed safety/authorization/general-purpose guardrails, the agent's own prompt override, workspace and agent default context, identity, and phase-specific planning/research/verification instructions. Other providers retain the original full system prompt. Regression tests verify compactness, preservation of mode instructions, and unchanged full policy delivery to non-Qwen providers. This reduces prompt payload and is expected to reduce local-model prefill work. After rebuilding the backend, the operator reran the same one-request preflight for `decision maker3` / `ollama/qwen3:1.7b`; the new result was `status=passed`, `marker_confirmed=true`, `latency_ms=25293`, compared with the earlier 39,902 ms result. The observed difference is **14,609 ms faster (36.6% lower latency)**. This is encouraging, direct before/after evidence on the same agent/model and preflight operation, but it is only one request in each condition: machine load, model warm-up/cache state, and other run-to-run effects were not controlled. Treat it as an observed improvement, not yet a repeatable benchmark or guaranteed task-level speedup. The next performance check is to collect repeated warm and cold runs under comparable conditions and compare medians and tail latency, then measure representative planning and end-to-end tasks. No capability-domain restriction, role limit, tool permission, approval rule, schema, or database behavior changed. No multi-agent, all-agent, tool-execution, external-service, payout, or production-readiness result is implied.

## Platform and deployment architecture

The project uses FastAPI, SQLAlchemy async persistence, Alembic migrations, PostgreSQL, Next.js, and Docker Compose. LiteLLM provides multi-provider model access. MCP and OpenAPI provide the connected-tool ecosystem. Browser and isolated sandbox workers are separate services.

LangGraph, Dify, n8n, and hosted agent platforms remain candidates for targeted integration, not dependencies claimed to be active. Any replacement of a subsystem should first demonstrate parity for persistence, supervised approval, per-agent permissions, tenant isolation, and commercial licensing.

## Verification state

The latest code-bearing revision `09bbfe2b81ac29d004324b1cc7ae87ee361750ce` passed [full pull-request validation 50736940029](https://github.com/ldc902/AI-ecosystem/actions/runs/50736940029): **1,184 backend tests passed with 6 warnings in 54.63 seconds**. SQLite migrations, PostgreSQL migrations applied twice, partial-migration recovery, and legacy version-table upgrade passed. The frontend type-check, Next.js production build, server/API rewrite smoke test, standalone Docker image and Docker/API proxy smoke tests passed. The isolated browser DNS-pinned egress smoke test and isolated sandbox policy smoke test also passed. This validates the benchmark and blocked/uncertain tool-result accounting changes at the stated revision. The earlier full pull-request validation at `7f736837701a74ac1b2ab08f3310a4816c6e2587` also passed [PR validation 50733281342](https://github.com/ldc902/AI-ecosystem/actions/runs/50733281342): 1,163 backend tests, frontend type-check and production build, Next.js runtime/API proxy smoke, and isolated browser and sandbox smoke checks. The frontend type-check, Next.js production build, server/API rewrite smoke test, standalone Docker image build, and Docker container/API-proxy smoke test passed. The isolated public-browser test passed DNS-pinned browsing through the egress proxy with direct browser egress blocked. The isolated sandbox test passed its non-root/policy isolation check. This validates the code at `7f736837701a74ac1b2ab08f3310a4816c6e2587`; the progress-documentation update is recorded separately. The matching [push validation 50733275893](https://github.com/ldc902/AI-ecosystem/actions/runs/50733275893) also passed the same 1,163-test backend suite with 6 warnings in 70.84 seconds. The PR workflow additionally exercised the frontend, browser, and sandbox suites.

Earlier validations remain historical evidence: [push validation 50729910784](https://github.com/ldc902/AI-ecosystem/actions/runs/50729910784) and [PR validation 50729915419](https://github.com/ldc902/AI-ecosystem/actions/runs/50729915419) each passed 1,160 backend tests with six warnings; [push validation 50728216266](https://github.com/ldc902/AI-ecosystem/actions/runs/50728216266) and [PR validation 50728222356](https://github.com/ldc902/AI-ecosystem/actions/runs/50728222356) each passed 1,155 backend tests with six warnings.

The eight provider-preflight tests cover a successful single inference request with no data writes, Ollama without an API key, unreadable credentials, safe handling of provider errors, missing/disabled agent/provider configuration, repeatable benchmark statistics without data writes, early stop on a failed warm-up request, and bounded sample counts. All eight passed in the backend suite. The orchestrator tests also exercise the blocked/uncertain status classification and the corrected partial outcomes for safely blocked external actions. The new Qwen3 text-prompt tests cover compact payload size, preservation of agent and phase-specific instructions, and retention of the full autonomy/collaboration policies for non-Qwen providers.

A successful live provider-preflight invocation for one operator-configured agent/model is confirmed above. This progress record does **not** claim a full end-to-end agent task, validated operation across every agent, successful connected-tool actions, live OAuth authorization, real-money payout, production deployment, or production-scale autonomy.

A green readiness `status` indicates database/schema readiness only. `execution_ready` additionally requires at least one enabled agent with a configured matching model provider and successful decryption of every provider credential preloaded by normal workflows. Partial model-provider coverage and private-repository coverage are reported separately; the readiness report does not claim that every enabled agent is runnable. The credential check proves stored Fernet decryptability, not that a remote provider accepts the key or that inference succeeds. The explicit provider-preflight confirmed one real request for `decision maker3`; it remains a one-agent provider check, not validation of full task execution or ecosystem readiness.

## Operator-reported local provider benchmark (2026-12-21)

After updating and rebuilding the backend image, the operator successfully ran the bounded benchmark for agent `decision maker3` (ID `0af13a18-7b6e-463f-bbbf-d1954cba7cf9`) using `ollama/qwen3:1.7b` with one warm-up and five measured calls. The command returned `status=passed`, `code=provider_benchmark_succeeded`, and `marker_confirmed=true`:

- Warm-up latency: **20,001 ms**.
- Measured latencies: **753, 681, 720, 624, 748 ms**.
- Measured minimum: **624 ms**; median: **720 ms**; reported nearest-rank p95 / maximum: **753 ms**.
- All five measured calls completed successfully.

The measured range was 624–753 ms after warm-up. The first call was much slower, but the benchmark does not isolate whether model load, initialization, caching, or other local conditions caused that difference. With only five measured samples, the reported p95 is the maximum observed sample, not a reliable production-tail estimate. This validates repeated tool-free inference for one agent/model only; it is not evidence of successful planning, task delivery, tool use, multi-agent work, or production readiness.

## Tool-free agent task-path preflight (new)

Added `backend/app/agent_task_preflight.py` and `backend/tests/test_agent_task_preflight.py`. Run it for the configured agent with:

```bash
docker compose exec backend python -m app.agent_task_preflight --agent-id YOUR_AGENT_ID
```

Use `--task "Your task here"` to supply a bounded text task; without it, the diagnostic requests a concise five-step checklist. It exercises the existing `LLMService.plan_task`, `LLMService.complete`, and `LLMService.verify_task_result` stages in sequence, validates the plan with the existing structured-plan builder, and applies `enforce_verification_coverage` at the kernel boundary. It reports per-stage and total latency, aggregate token usage, plan source, candidate deliverable, and the evidence-backed verification object.

The diagnostic is intentionally tool-free: it does not expose a tool schema, browser, integration, filesystem, or external-action capability, and it does not create a workflow run or write agent/provider records. It makes real provider calls (normally three, with a possible bounded verifier-repair call inside the existing verifier) and may incur normal model-usage charges. A model-planning failure or invalid plan uses the deterministic kernel fallback and is reported as `partial`, even if the candidate can subsequently be generated and verified. Missing acceptance-criterion coverage or verifier failure also remains partial. A `passed` result establishes only that one agent completed the text-only plan/generate/verify path; it does not establish tool-enabled execution, external artifact creation, independent supervisor review, multi-agent operation, OAuth, payout, or production deployment.

The new regression tests cover the plan/generate/verify sequence, no database-record writes, planner fallback reporting, missing verification coverage, absent matching providers, and suppression of provider exception details. GitHub Actions validation for this code change is pending and will be recorded below once the run completes.

The diagnostic's failure observability was then tightened. Planning, execution, and verification timings are now recorded even when the corresponding call raises an exception. The report classifies which stage failed and exposes only the exception class name, never the provider's raw error text. It distinguishes a thrown planning/provider error from an invalid or incomplete model-generated plan, and preserves the planning issue in early execution-failure and empty-output results. When execution fails, verification is explicitly marked `not_run`; when verification fails, its state remains `unavailable` and cannot be promoted to success. Three additional regression tests cover safe stage error/timing reporting, execution-stage failures, and the distinction between planner errors and invalid plans.

The code-bearing revision containing these observability changes is `5bee4007d301271d93100ba0c6d4d80fec542f1b`. GitHub Actions push run [50740146015](https://github.com/ldc902/AI-ecosystem/actions/runs/50740146015) and pull-request run [50740152027](https://github.com/ldc902/AI-ecosystem/actions/runs/50740152027) were queued when this document was updated; their results are not yet known. The immediately preceding task-preflight revision `930cca93acafdc9e8b54bb52ca9135082c712729` passed full [PR validation 50738888210](https://github.com/ldc902/AI-ecosystem/actions/runs/50738888210): **1,189 backend tests passed with 6 warnings in 50.65 seconds**, SQLite/PostgreSQL migration and recovery checks passed, and frontend type-check/build/runtime, isolated browser, and sandbox smoke jobs all passed. That green result predates the three new failure-observability tests and does not substitute for their pending validation.


## Production blockers and next work

1. Run the new tool-free task-path preflight on the configured Qwen3 agent and record its actual planning, deliverable-generation, and verification result. Then run a representative tool-enabled task with a harmless, approved operation and inspect its actual artifact/tool trace; repeat across more than one configured agent and in a real multi-agent handoff.
2. Configure OAuth applications and connected services needed for real workflows, and verify their live scopes, credentials, health, and permission boundaries.
3. Deploy to a controlled environment with production secrets, HTTPS/reverse proxy, exact CORS origins, backups and restore drills, observability, retention policy, and resource/cost limits.
4. Exercise independent execution, multi-agent handoffs, agent/group/workspace repository isolation, bounded child-agent creation, supervised review/revision, and checkpoint recovery against a real PostgreSQL deployment.
5. Verify external-write approval gates, recurring schedules, signed payout webhooks, invoice reconciliation, and payment-provider sandbox flows; reconcile a real test payout before claiming money-flow readiness.
6. Complete tenant-isolation, security, load, disaster-recovery, abuse, and cost testing before enabling customer-facing multi-tenant operation or claiming production-scale autonomy.
7. Continue exercising browser and sandbox paths as they change; the expanded CI filters now run both isolation suites for orchestration, model/tool execution, orchestration tests, and CI workflow changes.

## Documentation hygiene

The `docs/` directory contains exactly two files: this current progress record and `direct-instructions-from-the-owner.md`. The superseded `docs/current-project-state.md` record had already been removed in an earlier `eco44` commit. No other prior progress documents or records remained to delete. The owner directive is retained verbatim because it is the governing mandatory specification.

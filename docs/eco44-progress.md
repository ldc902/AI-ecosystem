# eco44 project progress

**Updated:** 2026-12-21  
**Active branch:** `eco44`  
**Base branch:** `main`  
**Base revision:** `e477b07e61f01a6cfeea2e37b9cec3daf1464112`

This is the sole current progress record. The mandatory [owner directive](direct-instructions-from-the-owner.md) remains authoritative and unchanged. Superseded progress narratives are intentionally not retained here; implementation history remains available in Git.

## This update: one-click, one-time income discovery from the app

The Income page now exposes **Run one scan now** independently of the optional daily schedule. The action reuses or creates the general-purpose read-only Income Scout, creates or reuses the stable `income-discovery` workflow session, prevents a duplicate click while a scan is active, queues the task through the ordinary independent-agent API, and opens the live workflow view. It does not create a recurring schedule. Daily discovery remains a separate optional action.

The scan uses the existing public research boundary: no applications, outreach, email, account creation, purchases, fees, publishing, or financial actions. Existing orchestrator logic converts retrieved public-page evidence into durable, unscored income leads. Unknown compensation and eligibility remain unknown; leads are not revenue.

**Validation:** code revision `a35e75b535c03792649b698e0b3a8aa53d5614ea` passed push validation [50767732028](https://github.com/ldc902/AI-ecosystem/actions/runs/50767732028) and full PR validation [50767738420](https://github.com/ldc902/AI-ecosystem/actions/runs/50767738420). The PR run passed **1,218 backend tests with 6 warnings**, SQLite/PostgreSQL migration and recovery checks, isolated browser egress, sandbox policy, frontend type-check and production build, Next.js API rewrite/runtime smoke, standalone Docker image, and Docker/API proxy smoke tests. The push run passed the applicable frontend and Docker/API checks.

**Runtime status:** the Income page action is implemented and CI-validated, but no scan has yet been executed against the owner's live configured provider/database from this repository session. The scan requires at least one enabled agent with a configured model and working research access. No live opportunity, accepted work, payout, or revenue is claimed.

## Owner requirements

The system is a real multi-agent platform, not a demo. Every agent must be independently usable and general-purpose, with no role/domain capability allowlist. Each task follows analyze → evaluate → plan → strategize → execute → verify. Agents retain session context and hand off upstream queries, context, responses, and relevant memory. Standalone and connected DAG workflows coexist. Parent agents may create or reuse bounded child agents when that improves execution. Workflows support supervised and unsupervised operation. Agents have private repositories, workflows can have shared repositories, and connected tools remain permission-scoped.

The system's primary objective is measurable economic value. Opportunities, estimates, approvals, invoices, and money actually received must remain separate states. Discovery or an agent report is not evidence of earned income.

## Current implementation

The application uses FastAPI, PostgreSQL/SQLAlchemy, Alembic, Next.js, Docker Compose, LiteLLM provider access, MCP/OpenAPI integrations, isolated browser and sandbox workers, durable workflow sessions/checkpoints, agent-private and shared repositories, connected-tool permission grants, supervised review, and income lifecycle records.

Core agent/runtime capabilities include:
- Mandatory pre-action analysis and a validated structured plan with observable acceptance criteria.
- Non-exhaustive capability classification and task-aware tool routing. Unclassified work remains valid; the agent receives the full exposed tool inventory.
- Independent agent runs, connected DAG execution, bounded specialist delegation, context/memory handoffs, durable checkpoints, and recovery.
- Iterative tool execution with duplicate-action suppression, execution leases, per-step tool-call limits, tool-result checkpoints, and post-execution verification.
- Kernel readiness diagnostics at `GET /api/v1/readiness`, provider credential checks, single-agent and paginated all-agent provider inference preflight, and paginated all-agent plan/generate/verify preflight.
- General-purpose agent prompts. Task-specific research or review runs can impose read-only boundaries without changing the persistent agent's broad capability contract.

The income workflow supports source discovery, evidence-based assessment, owner-confirmed qualification, preparation and approval of an exact proposal, owner-mediated submission records, delivery and milestones, invoice approval/issue, and reconciliation against authenticated payout-ledger events. It does not treat an opportunity lead or estimated amount as revenue.

## This update: final synthesis at the tool-turn limit

The agent runtime previously stopped after eight tool-enabled model turns with a generic no-final-answer message, even when the tool calls returned on the eighth turn had completed successfully. The kernel now passes the recorded tool-call transcript and results to one final **text-only** synthesis call. That call receives no executable tools and cannot perform additional actions. It must summarize only recorded evidence and disclose incomplete work or missing evidence. If synthesis fails, the runtime reports that limitation without claiming completion.

A regression test exercises eight distinct read-only tool calls and verifies that their final results reach the tool-free synthesis pass. The existing maximum of eight tool-enabled decision turns and twelve external tool calls per agent step remains unchanged. Both ceilings now use the same tool-free synthesis path, and a second regression test verifies synthesis after a single twelve-call batch.

## This update: bounded provider validation across all agents

The explicit provider preflight can now test every enabled agent's selected model and matching provider rather than silently choosing only the first compatible agent. The new `--all-agents` mode runs one tool-free 32-token inference sequentially for up to 10 agents per invocation, records individual model/provider/latency outcomes, continues after an agent-specific failure, and reports passed/failed counts plus `next_offset` for pagination. A missing provider or unreadable credential is reported against that agent; it does not suppress checks for the other agents.

Example:
```bash
docker compose exec backend python -m app.provider_preflight --all-agents
docker compose exec backend python -m app.provider_preflight --all-agents --max-agents 10 --offset 10
```
Use the returned `next_offset` for the next batch. A batch can pass while the overall status remains partial because other agents have not yet been tested. Each selected agent triggers a real provider request and may consume provider quota or incur charges. This check verifies model inference only; it does not validate that agent's complete tool-enabled task path.


## Operator read-only tool-dispatch preflight

A new operator-run command exercises a real one-agent orchestrator run through the normal internal tool dispatcher:

```bash
docker compose exec backend python -m app.agent_tool_preflight --agent-id YOUR_AGENT_ID
docker compose exec backend python -m app.agent_tool_preflight --all-agents
docker compose exec backend python -m app.agent_tool_preflight --all-agents --max-agents 3 --offset 3
docker compose exec backend python -m app.agent_tool_preflight --agent-id YOUR_AGENT_ID --model-tool-selection
docker compose exec backend python -m app.agent_tool_preflight --all-agents --model-tool-selection
```

The diagnostic has a server-enforced allowlist containing only `list_workspace_products`, which reads the selected agent's own private product warehouse. It disables web research, connected workflow edges, delegation, and all other tool schemas; the dispatcher separately rejects any unapproved tool call. It records a normal run, execution step, and tool-action audit entry. Normal internal repository initialization may occur, but connected-service inventory/permission synchronization is skipped. It does not modify workspace products, run code, invoke external services, publish content, send messages, or perform financial actions. The all-agent batch is sequential and capped at three; use `next_offset` to continue. Each agent may incur provider usage for planning and verification.

**Two execution paths:** by default, this exercises the kernel's deterministic explicit-tool route. Add `--model-tool-selection` to let the configured model choose the only exposed function and submit a real tool call through the orchestrator. Both paths share the same server-side allowlist, dispatch-time rejection guard, no-connector setup, and independent verification. The model-selected mode tests function-call choice against this one local read-only function; it does not test connected external integrations. The operator-supplied diagnostic prompt takes precedence over saved agent task hints, and preflight loads only the selected agent's model-provider credential, not auxiliary provider credentials. Each selected model may incur provider usage for planning, tool selection, final response, and verification.

**Adversarial dispatch regression:** the model-selection integration test now also injects a model response that requests `send_email`, even though only `list_workspace_products` was exposed. The dispatch-time guard returns an allowlist error to the model, leaves the work step partial, and produces no `AgentToolAction` row or connected-service permission record. The permitted-tool case remains covered in the same parameterized test. This validates the rejection path with a controlled fake model; it does not authorize or exercise real email sending.

**Corrected validation:** an initial PR run caught a test-authoring error: a broad text replacement changed the constructor of an unrelated test fixture. That fixture was restored, and the parameterized initializer was scoped to the intended preflight model in code revision `3abd38c2db03af8babbe35f3b2ebb259bf6f24e7`. No runtime source code was changed to address that fixture issue. The corrected revision passed PR run [50764889673](https://github.com/ldc902/AI-ecosystem/actions/runs/50764889673) and push run [50764883309](https://github.com/ldc902/AI-ecosystem/actions/runs/50764883309). Both passed **1,218 backend tests with 6 warnings**, SQLite and PostgreSQL migration/recovery checks, isolated public-browser egress, and isolated sandbox policy checks. The PR run additionally passed frontend type-check, production build, Next.js API rewrite/runtime smoke, standalone Docker image build, and Docker/API-proxy smoke. The push run skipped the frontend suite because no frontend files changed.

**Model-selection regression coverage:** the new integration test lets a fake configured model choose `list_workspace_products`, confirms that this is the only tool schema presented on both model turns, verifies that its result is returned to the model, and checks independent verification and the action audit. It also seeds an unrelated enabled provider and an existing connected service; the test confirms the unrelated provider secret is not decrypted and no connected-service permission records are created. A saved local-task hint on the agent profile is overridden by the fixed operator diagnostic prompt.

**Validation:** final code revision `f8eee665ea2ed09df76c3803a35ff4991f93ac86` passed full PR run [50761532901](https://github.com/ldc902/AI-ecosystem/actions/runs/50761532901) and matching push run [50761525553](https://github.com/ldc902/AI-ecosystem/actions/runs/50761525553). Both passed **1,217 backend tests with 6 warnings**, SQLite and PostgreSQL migrations/recovery, public-browser egress isolation, and sandbox policy tests. The PR run additionally passed frontend type-check, production build, Next.js API rewrite/runtime, standalone Docker image, and container/API-proxy smoke tests. The push run skipped the frontend suite because no frontend files changed.

**Runtime status:** both diagnostic modes are implemented and CI-tested, but neither has yet been run against the live configured agents/provider/database. The model-selection test uses a controlled fake model; it does not establish that the deployed model selects tools correctly or that external integrations work. No claim is made that live agents have completed external work or generated revenue.

## This update: structured per-agent verification evidence

The kernel now persists a bounded, machine-readable verification record inside each agent execution plan, alongside the existing human-readable verification report. The record includes a schema version, verified/incomplete/not-run state, normalized decision, summary, per-criterion status and evidence, and blockers. Text fields are bounded and passed through the existing secret-redaction routine before they are stored or included in run evidence exports.

When a verifier or provider is configured but the counterpart required to run verification is unavailable, the execution remains incomplete. When neither is configured, the structured record explicitly reports `unavailable` / `NOT_RUN` while preserving the prior status of successful authorized tool-only execution; it does not claim verification passed. A verifier exception records only the exception class in the structured record; its redacted diagnostic remains in the human-readable report. Downstream workflow inspection and run-deliverable exports can consume structured acceptance results without parsing Markdown. This does not replace independent runtime inspection or prove external state changes beyond their recorded tool evidence.

Workflow history now surfaces an aggregate count across the selected run or agent filter: verified, incomplete, not run, and not recorded. Each agent contribution shows its verification state and can expand to display the summary, per-criterion evidence, blockers, and verifier exception class. Historical executions without structured records are clearly counted as not recorded rather than being treated as verified.

Regression tests cover the persisted structured record, successful versus incomplete status, tool-only execution with verification marked unavailable, and redaction of bearer tokens and credential-like strings. Validation passed on the corrected revision `6d38ea736748c87e3fbe1c9b6f6a6b0102880b71`. The full PR run [50756235429](https://github.com/ldc902/AI-ecosystem/actions/runs/50756235429) passed with **1,208 backend tests and 6 warnings**, SQLite and PostgreSQL migrations/recovery checks, frontend type-check and production build, Next.js server/API rewrite and standalone Docker/API-proxy smoke tests, isolated public browser egress, and sandbox policy checks. The matching push run [50756228149](https://github.com/ldc902/AI-ecosystem/actions/runs/50756228149) also passed all applicable jobs.

The workflow-history verification UI passed on revision `4a2f460838f0d87fd5a71bb1e106d8a6b8163e4f`. Full PR run [50756827315](https://github.com/ldc902/AI-ecosystem/actions/runs/50756827315) passed with **1,208 backend tests and 6 warnings**, frontend type-check and production build, Next.js server/API rewrite and standalone Docker/API-proxy smoke tests, isolated public browser egress, and sandbox policy checks. Push run [50756821505](https://github.com/ldc902/AI-ecosystem/actions/runs/50756821505) passed all applicable frontend jobs.

## Income review deliverables

Each opportunity can be reviewed by an existing general-purpose agent in a dedicated persistent workflow session. The dashboard can load recent review reports, reopen the exact session, and export or copy completed reports as Markdown with source URL, run ID, status, timestamp, final report, and recorded step errors. This is research output only; it does not advance qualification, submission, invoice, or cash-ledger states.

The default Income Scout remains a general-purpose agent. Its scheduled discovery task is scoped to public-source research for that invocation and cannot apply, contact, submit, publish, purchase, pay, or alter opportunity lifecycle state.

## This update: evidence-backed run deliverable bundles

Every run now has a single downloadable evidence bundle from the workflow session history. The API endpoint `GET /api/v1/runs/{run_id}/deliverables/archive` creates a ZIP containing the recorded request and result, an execution-trace JSON file, and persisted source/product files and binary image/video/audio assets linked to that exact run. The UI exposes this as **Export bundle** on each run listed in the active workflow session history; the download request uses the existing application API key.

The bundle's `manifest.json` identifies each packaged evidence file by path, media type, byte size, and SHA-256 digest. Product file paths and stored binary encodings are revalidated before export. The archive has a 128 MiB uncompressed and compressed size limit, returns a clear error when the run is missing or an output is invalid, and preserves the run's recorded status so partial or failed work is not represented as completed. Outputs from other runs are not mixed into the bundle.

The export intentionally excludes connector credentials, raw tool-action arguments, resumable execution checkpoints, and external media source URLs. Media whose bytes are not stored in the workspace is listed as unavailable in the manifest rather than fetched through an untrusted URL. The bundle is an audit and handoff aid, not independent proof that a customer accepted work or that income was received.

Three backend regression tests cover run-scoped product/media inclusion, trace and manifest checksums, credential/source-URL exclusion, missing runs, unsafe legacy paths, and archive size limits. The frontend adds a per-run download control with in-progress and error feedback.

## Validation

The full current implementation revision `b2b6341` passed pull-request validation [run 50753837531](https://github.com/ldc902/AI-ecosystem/actions/runs/50753837531): **1,207 backend tests passed with 6 warnings**, SQLite and PostgreSQL migration/recovery checks, frontend type-check and production build/runtime smoke, standalone Next.js Docker image and API-proxy smoke, isolated public-browser smoke, and isolated sandbox policy smoke. The same revision passed push validation [run 50753830421](https://github.com/ldc902/AI-ecosystem/actions/runs/50753830421), including frontend type-check/build and Docker/API-proxy smoke. The 3 new backend tests specifically exercise the run deliverables archive; the 1,204 existing tests continue passing.

The previous implementation revision `9393db8` also passed its earlier full checks [PR run 50751116424](https://github.com/ldc902/AI-ecosystem/actions/runs/50751116424), with 1,204 backend tests and 6 warnings. The first PR attempt for that revision encountered a timing-sensitive assertion in the existing concurrent-specialist test; the targeted backend rerun passed. Earlier temporary fixture failures were corrected before successful validation. Commit `2be0bd4` had also passed its full PR checks [run 50748091577](https://github.com/ldc902/AI-ecosystem/actions/runs/50748091577), with 1,198 backend tests and all other checks green.

## Operational readiness

The branch is not being represented as production-ready or as already generating income. Remaining verification includes:
1. Run the all-agent plan/generate/verify preflight against the actual configured agents; resolve provider/configuration failures.
2. Exercise representative harmless tool-enabled tasks and inspect real traces, generated artifacts, multi-agent handoffs, private/shared repository isolation, supervised review/revision, checkpoint recovery, and exported run bundles from the deployed UI.
3. Validate actual integration grants, OAuth, provider stability/latency, deployment infrastructure, monitoring, backup/restore, tenant isolation, security, load, and cost controls.
4. Exercise the income lifecycle with test providers, source evidence, signed payout events, and a reconciled test payout before making any real-money claims.

The PR remains a draft. No merge or production deployment has been performed. No email sending, payment, purchase, trade, transfer, or other external high-impact authority is implied by these changes.

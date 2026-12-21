# eco44 project progress

**Updated:** 2026-12-21  
**Active branch:** `eco44`  
**Base branch:** `main`  
**Base revision:** `e477b07e61f01a6cfeea2e37b9cec3daf1464112`

This is the sole current progress record. The mandatory [owner directive](direct-instructions-from-the-owner.md) remains authoritative and unchanged. Superseded progress narratives are intentionally not retained here; implementation history remains available in Git.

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

## Income review deliverables

Each opportunity can be reviewed by an existing general-purpose agent in a dedicated persistent workflow session. The dashboard can load recent review reports, reopen the exact session, and export or copy completed reports as Markdown with source URL, run ID, status, timestamp, final report, and recorded step errors. This is research output only; it does not advance qualification, submission, invoice, or cash-ledger states.

The default Income Scout remains a general-purpose agent. Its scheduled discovery task is scoped to public-source research for that invocation and cannot apply, contact, submit, publish, purchase, pay, or alter opportunity lifecycle state.

## Validation

The previous branch head `abb3a9e57d6b08607766777dcb708969fb16a347` passed full pull-request validation [run 50746269171](https://github.com/ldc902/AI-ecosystem/actions/runs/50746269171): **1,198 backend tests passed with 6 warnings**, frontend type-check and production build/runtime smoke, isolated browser smoke, and isolated sandbox checks. Commit `2be0bd4` also passed both push and pull-request checks [PR run 50748091577](https://github.com/ldc902/AI-ecosystem/actions/runs/50748091577), including backend, frontend, browser, and sandbox validation. Its push run [50746264323](https://github.com/ldc902/AI-ecosystem/actions/runs/50746264323) passed frontend checks; backend/browser/sandbox suites were skipped by the push component filter.

The first validation of commit `25b3107` passed frontend, browser, and sandbox checks but failed one new regression test because its fixture omitted the enabled stub provider row. That prevented the independent verifier from running and correctly left the test run partial. Commit `ee6fd68` fixes the fixture; the validation of that correction is being checked. The current change extends the same tool-free synthesis to the separate twelve-call ceiling and adds a regression test for a twelve-call batch.

The first CI run for `28a7614` passed migrations and all but one backend test (975 passed). The failure was fixture-only: the new multi-agent database fixture reused normalized display names that the agents table correctly requires to be unique. The first repair assigned distinct names at the call sites but left the test helper's signature unchanged. This follow-up updates the helper to accept and persist each supplied name; the next run will validate the corrected fixtures as well as provider preflight behavior.

## Operational readiness

The branch is not being represented as production-ready or as already generating income. Remaining verification includes:
1. Run the all-agent plan/generate/verify preflight against the actual configured agents; resolve provider/configuration failures.
2. Exercise representative harmless tool-enabled tasks and inspect real traces, generated artifacts, multi-agent handoffs, private/shared repository isolation, supervised review/revision, and checkpoint recovery.
3. Validate actual integration grants, OAuth, provider stability/latency, deployment infrastructure, monitoring, backup/restore, tenant isolation, security, load, and cost controls.
4. Exercise the income lifecycle with test providers, source evidence, signed payout events, and a reconciled test payout before making any real-money claims.

The PR remains a draft. No merge or production deployment has been performed. No email sending, payment, purchase, trade, transfer, or other external high-impact authority is implied by these changes.

# eco44 project progress

**Updated:** 2026-12-21  
**Active branch:** `eco44`  
**Base branch:** `main`  
**Base revision:** `e477b07e61f01a6cfeea2e37b9cec3daf1464112`  
**Revision when the consolidated eco44 progress record was established:** `9105a82c7e2e5d7cab4807c2912a5a11ac9fefed`

This is the sole current progress record for `eco44`. The mandatory [owner directive](direct-instructions-from-the-owner.md) remains authoritative and unchanged. Historical implementation details are available in Git commit history; superseded progress narratives are not retained in this document.

## Owner requirements and current architecture

The project is a real multi-agent system, not a demo. The mandatory requirements include:
- Every agent can receive and execute an independent task, as well as participate in connected workflows.
- Agents remain general-purpose; task domains and agent roles are not used as capability allowlists.
- Each task is analyzed, evaluated, planned, and strategized before execution.
- Agents retain session context and hand off upstream query, context, response, and memory to downstream agents.
- Workflows support independent agents, directed input/output connections, bounded child-agent delegation, and supervised or unsupervised operation.
- Agents have private data repositories; workflows can use shared repositories; connected tools are tracked and permissioned.
- Revenue-oriented workflows distinguish opportunities, estimates, approved amounts, and money actually received.

Implemented application foundations include FastAPI, PostgreSQL/SQLAlchemy, Alembic, Next.js, Docker Compose, multi-provider model access through LiteLLM, MCP/OpenAPI integrations, isolated browser and sandbox workers, durable workflow sessions/checkpoints, agent and shared repositories, supervised review, provider credentials, and revenue/income lifecycle records.

## Current runtime capabilities
The income-discovery schedule creates a general-purpose agent, not a permanently restricted research-only agent. Its default system prompt preserves the universal analyze/plan/execute contract and available capabilities; the scheduled query scopes that particular run to public research and explicitly prohibits applications, contacts, submissions, purchases, fees, contracts, and unsupported income claims. When the existing scout exactly matches the previous app-generated default description and system-prompt signature, the scheduler setup upgrades that legacy default. Customized scout prompts are left untouched. This keeps the task read-only without turning a task-specific boundary into a permanent agent capability restriction.


The `eco44` branch includes:
- Mandatory no-tools task planning, structured acceptance criteria, capability-aware work units, execution context, and post-execution verification.
- Independent agent runs and connected DAG workflows with context/memory handoffs.
- Bounded parent/child delegation and supervised reviewer feedback/revision.
- Agent-private and shared repository scopes, connected-tool inventory, and per-agent integration permissions.
- Kernel readiness diagnostics at `GET /api/v1/readiness`, which report safe configuration and migration metadata rather than performing live model inference.
- Explicit provider inference checks and bounded latency benchmarks through `app.provider_preflight`.
- A tool-free task-path diagnostic through `app.agent_task_preflight`, which exercises plan, generate, and verify stages without invoking tools or persisting task output.

## This update: reusable opportunity review deliverables
Each saved report also links back to its persistent workflow session. Opening that session restores it in the workflow workspace so the owner can ask follow-up questions, inspect delegated work and continue the discussion with the same session memory.


Completed agent-review reports can now be exported as Markdown files or copied to the clipboard directly from the income dashboard. Each export includes the opportunity title and original source URL, review run ID and status, review timestamp, final agent report, and recorded agent-step errors. In-progress runs remain non-exportable until a final report exists.

This provides a portable, provenance-labelled work product for external review and later use without changing the opportunity's verified-economics, owner-qualification, submission, invoice, or cash-ledger states. Clipboard failures are surfaced in the card rather than silently treated as success.

## This update: persisted agent-review reports in the income dashboard
The report loader now uses exact `GET /api/v1/workflow-sessions/{session_id}` lookup rather than scanning the newest 100 sessions, so older/archived review sessions remain discoverable. It also recognizes all persisted waiting states as active and will reopen those sessions instead of dispatching another overlapping review.


The income dashboard can now reopen the recent run history for each opportunity's dedicated review session. **Load saved review reports** retrieves only that opportunity's newest eight workflow runs and shows their status, creation time, final report, and any agent-step errors. Loading is on demand rather than issuing a request for every lead when the dashboard opens.

This makes the agent's research deliverable visible after navigating back from the supervised workflow. In-progress reviews are shown as in progress rather than presented as completed reports; failed agent-step errors remain visible for follow-up. Reports remain workflow outputs and do not update the opportunity's assessment, lifecycle, qualification, or cash ledger.

## This update: lead-specific agent research and review

The income dashboard now offers **Review with an agent** for each saved opportunity. It launches the existing general-purpose agent runtime in a dedicated persistent workflow session keyed to the lead, so follow-up research for that source retains its own context instead of mixing unrelated opportunities.

The review asks the agent to inspect the original listing and official terms, validate dates and eligibility, identify restrictions on automated work, check payout rails and fees, distinguish source-confirmed economics from estimates and unknowns, assess whether the work can be completed lawfully by agents, and recommend reject/monitor/owner-assessment with an execution plan. The agent may delegate useful specialist checks through the existing bounded child-agent mechanism. A repeated click reopens an active run instead of starting duplicate model work.

The review runs in supervised mode and its invocation-specific boundary is public research and analysis only. It cannot apply, contact, email, submit, create accounts, publish, purchase, sign, pay, trade, transfer funds, change the lead lifecycle, or report revenue. Its output is an agent research report, not an owner-verified assessment, qualification, approval, or payment record. The existing verified-economics and owner-confirmed pipeline remains authoritative.

This closes the gap between discovery and assessment without adding a new database table or weakening external-action gates. It uses the existing durable workflow sessions, run history, general-purpose agent, and bounded delegation.

## This update: scalable all-agent task-path preflight

Extended the batch mode in `backend/app/agent_task_preflight.py` so populations larger than the per-invocation cap can be covered without retesting the same first agents:

```bash
docker compose exec backend python -m app.agent_task_preflight --all-agents
```

Each result returns `next_offset`. Continue with the exact returned offset:

```bash
docker compose exec backend python -m app.agent_task_preflight --all-agents --offset 10
```

The offset is zero-based and the enabled-agent list is ordered by agent ID for stable pagination. Complete pages against an unchanged enabled-agent list; restart from offset 0 if agents are added, disabled, or removed between batch invocations. Use `--max-agents 1..10` to set a smaller batch. Each invocation reports:
- `batch_status`: whether the selected agents passed, were partial, or failed.
- `status`: whole-population status; it is `passed` only when one invocation covered and passed every enabled agent.
- `agents_before_offset`, `agents_not_in_batch_count`, `agents_remaining_after_batch`, and `next_offset`: explicit batch coverage and pagination information.
- Aggregate input/output/total token usage and summed elapsed latency for the selected batch.

The batch remains sequential and tool-free, does not persist task outputs or change agent/provider records, and can incur real model-usage charges. It still validates only the plan/generate/verify text path, not connected tools or external actions.

The latest completed full pull-request validation at revision `29ed795d9ca4e745ae27c843a9379cbf900cd37d` passed [CI run 50742996941](https://github.com/ldc902/AI-ecosystem/actions/runs/50742996941): **1,197 backend tests passed with 6 warnings in 58.10 seconds**, PostgreSQL/SQLite migration and recovery checks, frontend type-check and production build/runtime smoke tests, and isolated browser and sandbox tests. The full validation predates the general-purpose scout prompt update in this revision.

## Validation and current readiness

The all-agent batch implementation at `c4791f46d4d433e364540785be0325da415e9003` passed push validation [50740926631](https://github.com/ldc902/AI-ecosystem/actions/runs/50740926631) and full pull-request validation [50740930673](https://github.com/ldc902/AI-ecosystem/actions/runs/50740930673). The pull-request run passed 1,195 backend tests with 6 warnings in 59.61 seconds, SQLite and PostgreSQL migration/recovery checks, frontend type-check and production build/runtime/Docker smoke tests, and isolated browser and sandbox smoke tests. This validation predates the offset-based scalability changes in the current update.

A successful `/api/v1/readiness` status indicates database and schema readiness. `execution_ready` indicates at least one enabled agent has a matching configured provider and preloaded provider credentials are decryptable; it does not guarantee every enabled agent is configured. The batch preflight can verify configured enabled agents' tool-free task path when an operator explicitly runs it; larger populations can be covered in stable pages using each response's `next_offset`.

The project is not being represented as production-ready or as already generating revenue. Remaining operational verification includes:
1. Run the all-agent task-path preflight against the actual configured agents; resolve provider/configuration failures and incomplete plan or verification results.
2. Run representative, harmless tool-enabled tasks with explicit permissions and inspect real tool traces and artifacts.
3. Validate connected integrations, OAuth scopes, private/shared repository isolation, multi-agent handoffs, child-agent limits, supervised review/revision, and checkpoint recovery on the deployment database.
4. Exercise income-opportunity evidence, invoice reconciliation, provider sandbox flows, signed payout events, and a reconciled test payout before making money-flow claims.
5. Complete production deployment controls, monitoring, backup/restore, tenant isolation, security, load, disaster-recovery, abuse, and cost testing.


The previous code head `3d1699c4e2d9a4720a8206b38845b0658260f995` passed push validation `50744023632`, including frontend type-check, production build, and runtime smoke tests. Full pull-request validation `50744030721` was still running backend, isolated-browser, and sandbox suites when this progress update was prepared; this note does not mark those suites as passed.

No capability-domain allowlist, agent-role restriction, tool permission, external-action approval rule, or money-movement authority was added by the batch preflight. The owner directive is preserved verbatim.



The prior code revision `857f162b32bf38fccaf6ea897c3cd174cdd08b84` initially exposed a duplicate TypeScript `Run` import in push type-check `50745388541`; the duplicate is removed in this revision. The corresponding full pull-request run `50745393601` is being checked separately.

The lead-review implementation at `41ea22b234bb884f168caad6fbc5ca9b0d83d2cf` passed both push validation [50744700473](https://github.com/ldc902/AI-ecosystem/actions/runs/50744700473) and full pull-request validation [50744706941](https://github.com/ldc902/AI-ecosystem/actions/runs/50744706941), including frontend type-check/build/runtime/Docker smoke tests, backend tests, isolated browser smoke tests, and isolated sandbox image checks.


The session-lookup fix at `2c68bcf0e0733f640702ae3549ad6a99c9922e93` passed push validation [50745633546](https://github.com/ldc902/AI-ecosystem/actions/runs/50745633546) and full pull-request validation [50745640746](https://github.com/ldc902/AI-ecosystem/actions/runs/50745640746), including frontend type-check/build/runtime smoke tests, backend tests, isolated browser checks, and sandbox checks.

# eco45 project progress

**Updated:** 2026-12-24  
**Active branch:** `eco45`  
**Base branch:** `main`  
**Base revision:** `d3d126b06947a466c59bb6b853ef632149ad9f75`

This is the single current progress record. The mandatory [owner directive](direct-instructions-from-the-owner.md) remains authoritative and is preserved unchanged. Superseded standalone progress files are not retained; implementation history remains available in Git.

## Objective and architecture

Build a real, general-purpose, self-operating multi-agent ecosystem—not a task-specific assistant. Each agent must accept broad tasks, analyze and plan before acting, use its actual runtime capabilities, execute and verify deliverables, preserve session/workflow context, and report evidence and blockers.

The implementation is organized around the owner requirements:

- **Independent and connected agents:** agents can run independently or as directed workflow nodes, with input/output handoff, explicit dependencies, cycle checks and ordered execution.
- **Plan-first execution:** a shared kernel contract requires analysis, evaluation, goals, acceptance criteria, context, prerequisites, strategy, risks, permissions and verification before subsequent actions.
- **Versatile capability access:** agent runs expose permission-filtered built-in and connected MCP/OpenAPI tools across research, software, business, finance, media, communications, repositories and workflow operations. Capability labels are routing hints, not role restrictions.
- **Autonomy and collaboration:** bounded child-agent creation, parent task assignment, specialist acceptance checks, dependency waves, saved workflow state, worker leases, retry/recovery guards and concurrency controls are implemented.
- **Supervision:** unsupervised execution is the default; supervised execution adds independent review and an owner approval/revision gate that can route feedback to the responsible agent.
- **Memory and repositories:** agent-private, group, workspace, user-shared and ecosystem repositories; private/workflow memory; run history; handoff context and checkpoints support continuity with ownership/scope checks.
- **Scoped tools and governance:** MCP and OpenAPI operations are catalogued and granted per agent. Discovery does not grant authorization; owner approval, read/write permission, task intent and audit remain separate controls.
- **Product engineering and verification:** private product workspaces support software, websites, games, dashboards, APIs, documentation and digital-product artifacts. The network-disabled sandbox supports Python/Node checks and execution, offline Node builds, HTML/CSS reference checks, JavaScript/TypeScript local dependency checks, OpenAPI structural checks, text/document/data parsing, and loopback-only Python/Node API smoke tests with OpenAPI request/response schema validation.
- **Commercial pathways:** diversified business-model evaluation, buyer-validation evidence, go-to-market planning, channel measurement, prospect progression, accepted pilot delivery, invoice workflows and a reversal-aware, signature-verified income ledger support multiple lawful monetization routes. Employment and paid tasks are optional paths, not the ecosystem's sole objective.

## 2026-12-24 implementation: revision-bound product verification history

Connected isolated product checks to durable, agent-readable artifact provenance without introducing a new database table or migration.

- Every `run_workspace_product_check` invocation fingerprints the exact validated product file map using deterministic canonical JSON and SHA-256 (`sha256-canonical-json-v1`). The fingerprint, algorithm identifier and file count are stored in the existing `AgentToolAction` audit record and returned with the check result.
- Added the read-only `get_workspace_product_check_history` agent tool. It returns recent prior checks for a product, including operation, path, timestamp, audit/result status, exit code, concise output summary and the fingerprint of the exact revision that was checked.
- Each historical fingerprint is compared with the product's current saved revision. An old passing result is therefore marked stale after files change; legacy records without a fingerprint are marked unknown rather than assumed current.
- History retrieval first enforces the existing private-product ownership check and queries only audit records for the requesting agent. Another agent's product checks are not exposed.
- The history scan is bounded to the latest 500 product-check audit records for the agent; the response reports when this scan cap is reached and when additional matching history remains beyond the requested page.
- The tool is read-only. It does not rerun checks, modify product files, publish artifacts, connect services, send messages, change permissions or initiate commercial activity.

## 2026-12-24 follow-up: revision-aware repeated checks and complete product lifecycle

Extended the provenance work into the actual agent execution path so deduplication is revision-aware rather than blocking a valid re-test after a source edit.

- The invocation fingerprint for `run_workspace_product_check` now includes the SHA-256 of the agent-owned product's current validated file map. The fingerprint is computed only after enforcing the requesting agent's ownership and product-file validation.
- The durable tool-history reconstruction reads the revision fingerprint from the prior check result and uses it when restoring the completed invocation key. An identical tool/action/path against the same product revision remains suppressed; the same check against a changed file revision gets a different key and can execute.
- The behavior preserves idempotency for repeated checks of unchanged content while allowing the agent to re-run a check after changing the same product. It adds no table or migration, does not loosen sandbox isolation, and does not create an exception for external side effects.
- The integration test now drives the full agent lifecycle: create one private product; run a first check; revise that same product; repeat the same check action and path on the new revision; read the check history; and verify that both executions passed, the first result is stale, and the latest result applies to the current files. A focused regression also verifies stable fingerprints for an unchanged revision and distinct fingerprints for changed revisions.
- The history read and check evidence remain scoped to the owning agent and persist in the existing `AgentToolAction` audit trail. No external publishing, contacting, purchasing, spending or deployment occurs.

## Verification and release status

- Before this follow-up, exact branch head `d47340f5a460ddcfa097cdc2e93cce89b4461dd1` passed both push workflow [#51619761381](https://github.com/ldc902/AI-ecosystem/actions/runs/51619761381) and PR workflow [#51619767440](https://github.com/ldc902/AI-ecosystem/actions/runs/51619767440). The first revision-history implementation at [`33b317e`](https://github.com/ldc902/AI-ecosystem/commit/33b317e1bb4a0aa2bd0c547ef5645f83b49df806) also passed both full workflows, with **1,437 backend tests passed, 6 warnings**.
- Exact current implementation head [`63e5e39`](https://github.com/ldc902/AI-ecosystem/commit/63e5e39abdb4f5ab46e84873634abbfbec9a5d8d) passed push workflow [#51623165570](https://github.com/ldc902/AI-ecosystem/actions/runs/51623165570): backend **1,439 passed, 6 warnings in 51.49 seconds**; database migrations/recovery, sandbox-container policy smoke and public-browser no-direct-egress checks passed. The frontend job was skipped by the push changed-path filter.
- The exact-head PR workflow [#51623172054](https://github.com/ldc902/AI-ecosystem/actions/runs/51623172054) completed with **all five jobs passed**: affected-component detection; backend and database migration/recovery; frontend type-check, production build, runtime/API rewrite and standalone Docker smoke; DNS-pinned browser/no-direct-egress smoke; and isolated sandbox-container policy smoke. Backend: **1,439 passed, 6 warnings in 56.74 seconds**.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; it has not been merged. No production deployment or live commercial transaction was performed.

## 2026-12-24 follow-up: privacy-safe product verification continuity across sessions

- Added a bounded shareable verification-receipt extractor to the agent-memory persistence path. It accepts only results paired with an actual `run_workspace_product_check` tool call and validates the supported check action, result state, fingerprint algorithm, 64-character SHA-256 revision digest and numeric metadata before sharing anything.
- The receipt carries only the check action and status, exact saved-file revision digest, fingerprint algorithm, file count and a validated exit code. It deliberately excludes product IDs and names, file paths, source contents, tool arguments/transcripts, stdout/stderr and credentials.
- The receipt is prepended to the normal workflow-shared memory contribution so it survives the existing bounded memory retention and can be delivered to direct successors through the validated handoff mechanism. The original tool transcript remains in the owning agent's private memory; no private product repository is shared.
- Fixed the `search_workflow_memory` orchestrator dispatch to search prior sessions instead of always forcing the current session ID. Search remains limited to the active workflow's participant agent IDs; agents outside the run are still excluded. Explicit session-scoped searches remain supported by the memory service.
- Resumed agent execution continues to use the saved checkpoint/tool history. The receipt is created when the agent turn is durably remembered after completion, not from incomplete or pending tool calls.
- Reused the current private/shared memory tables and handoff envelopes. No database migration, new table, external integration, buyer contact, publication, spending or financial transfer was introduced.

### Verification

- Added three tests covering strict receipt parsing and privacy exclusion, rejection of malformed/untrusted and unrelated tool results, and cross-session retrieval restricted to participating agents.
- Exact implementation head [`3dc350f`](https://github.com/ldc902/AI-ecosystem/commit/3dc350f41e70f5fcd8ecdb2bccc478df31c276d1) passed push workflow [#51627577675](https://github.com/ldc902/AI-ecosystem/actions/runs/51627577675): backend **1,442 passed, 6 warnings in 58.14 seconds**. The strengthened orchestrator test retrieves an earlier-session contribution through the real search-tool dispatch and excludes non-participants.
- Exact implementation head also passed PR workflow [#51627584318](https://github.com/ldc902/AI-ecosystem/actions/runs/51627584318): **all five jobs passed**. Backend: **1,442 passed, 6 warnings in 81.66 seconds**. SQLite/PostgreSQL migrations and recovery, frontend type-check/production/Docker/API smoke, isolated sandbox policy and public-browser no-direct-egress checks passed.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; this work is not merged or deployed. Automated checks do not establish a live buyer, customer, paid pilot or received revenue.

## 2026-12-24 follow-up: owner-scoped product recovery and stale-check repair across sessions

Extended the earlier metadata-only verification receipt into a practical owner-controlled resume path. This allows the same agent to continue its own saved digital product in a different workflow session without making private product files available to collaborators.

- Added the read-only `search_agent_private_memory` tool. It accepts a search phrase but no agent ID; the runtime always scopes the lookup to the currently executing agent and excludes the active run. Historical memory is redacted before it is returned.
- Added a bounded search of the same agent's private product-action audit records to recover product identity reliably even when a long private-memory excerpt has been truncated. The lookup scans at most 500 of that agent's recent product create/update/check/history actions and returns at most 10 matching metadata records. It includes only the product ID/name, operation, audit/result state, validated revision digest and timestamp; it never returns product source files, file paths, raw tool transcripts, stdout/stderr or credentials.
- The private lookup cannot select or query another agent. The integration test seeds an outsider's private memory, a private product and a product-action record with the same display name as the owner's product; none of that outsider data is returned to the owner.
- Updated the shared-memory search-tool guidance to use both privacy layers when resuming: retrieve the identity-free shared verification receipt, recover product identity from the owner's private history, confirm the artifact with `list_workspace_products`, then consult `get_workspace_product_check_history` before making a revision or relying on a prior pass.
- Added a two-run integration scenario using the same owner agent and two distinct workflow session IDs. The resumed agent retrieves the earlier receipt, locates its own private product, updates it, sees that the old Node check no longer matches the current revision, reruns the check, and records a new passing result. The test verifies the two persisted check digests differ, the old result is marked stale, the new result is passing, and the recomputed digest of the final saved files equals the new check's digest.
- The scenario asserts the durable action records rather than assuming a fixed number of model turns or forcing an identical read-only history call to run twice. The sandbox adapter is stubbed for deterministic local integration testing; the real CI sandbox policy job remains independently checked.
- Reused existing private memory, product and audit tables. No migration or new table was added. No external service, publication, buyer contact, purchase, spending, transfer or deployment was initiated.

### Verification

- Exact code head [`902af85`](https://github.com/ldc902/AI-ecosystem/commit/902af853d43c1022c039ffb3f6a07b12ea02fcea) passed push workflow [#51633906865](https://github.com/ldc902/AI-ecosystem/actions/runs/51633906865): backend **1,443 passed, 6 warnings in 78.51 seconds**. The cross-session resume test passed.
- The same exact code head passed PR workflow [#51633914413](https://github.com/ldc902/AI-ecosystem/actions/runs/51633914413): **all five jobs passed**. Backend: **1,443 passed, 6 warnings in 62.44 seconds**. SQLite/PostgreSQL migration and recovery, frontend type-check/production/Docker/API smoke, isolated sandbox policy and public-browser no-direct-egress checks all passed.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; this increment is not merged or deployed. Passing CI does not establish production readiness or received revenue.

## Production gates and evidence boundaries

Before production use, configure and verify real model providers and required OAuth/integrations; establish managed secrets, HTTPS/reverse-proxy policy, exact CORS, backups and restore drills, monitoring, retention, load/concurrency and recovery testing, supervised approval procedures, and provider-specific signed payout/webhook reconciliation. Verify platform terms, deployment capacity, abuse controls, support and cost limits.

A successful local/CI check proves only its declared scope. A configured provider does not prove inference succeeds; a tool catalog entry does not prove authorization; a saved prototype does not prove buyer demand; an opportunity, agreement, contract or invoice is not received cash. Only trustworthy reconciled ledger evidence establishes received income. No production-readiness or revenue claim is made here.

## Next engineering priorities

1. Extend private product recovery into an explicit, owner-authorized artifact handoff: create a bounded, revision-pinned shared copy for selected successor agents, preserve the original private product, and test that only named recipients can read or continue the shared copy.
2. Close provider/OAuth/MCP/OpenAPI setup gaps with real credentials and repeatable owner-authorized end-to-end checks.
3. Validate supervised review/revision, durable recovery, private/shared repository boundaries and bounded delegation under realistic multi-agent load.
4. Demonstrate an owner-authorized delivery-to-reconciled-payment path before claiming revenue or enabling unattended external actions.


## 2026-12-25 scheduled session: fresh opportunity, repository and connection audit

Owner update — 25 December 2026.

### Paid-work review (primary sources checked 2026-12-25)

- Rechecked the OpenTrain SWE-Bench Task Engineer and Evaluator listing: https://www.opentrain.ai/jobs/swe-bench-task-engineer-and-evaluator--cmxzz46jb001907i7jf161fno/
- The listing remains posted 2026-12-23 at $20 USD/hour, 20 hours/week, 4–8 weeks, remote/worldwide. It requires advanced Python, production software engineering experience, Git/GitHub, automated tests/CI, and a bachelor's or master's degree in a related field. It does not explicitly state that applicant work products may be AI-generated or that the hiring assessment may be performed by an AI assistant.
- OpenTrain's current trainer payout documentation says freelancers are paid through Stripe-hosted bank payouts after funded milestones are completed and approved; bank country must match the account profile country; OpenTrain currently supports bank payouts in 120 countries/territories. The secure payout setup collects identity, tax and bank details; no separate Stripe account should be created. Source: https://www.opentrain.ai/docs/trainers/payments-payouts/
- Eligibility of the owner's specific bank destination cannot be confirmed without the account holder completing secure country/identity/payout setup. No account was created, no application or assessment was submitted, no funded milestone was offered, and no billable deliverable or revenue was produced. The job remains a lead only.
- The listing does not authorize ChatGPT to impersonate the applicant or satisfy personal degree, experience or availability attestations. No credentials or availability were invented.

### Gmail connection check

- A fresh Gmail profile lookup on 2026-12-25 returned an empty profile object (no usable sender name or email). Sender identity could not be confirmed, so no external outreach was sent.
- A private owner-action draft was created without external recipients. It requests a valid Gmail identity/connection before any outreach. No banking or identity details were included.
- Draft: https://mail.google.com/mail/?authuser=ledinhcuong2020tpqt@gmail.com#all?compose=thread-f:1885531206961665424%2Bmsg-a:r-1425487397127644826

### eco45 repository audit (2026-12-25)

- Re-read `docs/direct-instructions-from-the-owner.md` (blob `1164d257c9d5863977121f2f2809a189baaa44fb`) and this canonical progress record before making changes.
- GitHub compare `main...eco45` reports eco45 is **227 commits ahead and 0 behind**; merge base is `d3d126b06947a466c59bb6b853ef632149ad9f75`. No branch switch, reset, rebase, merge or overwrite was performed.
- The latest implementation SHA recorded in this progress file is `902af853d43c1022c039ffb3f6a07b12ea02fcea`. Fresh GitHub Actions lookup confirms push run [#51633906865](https://github.com/ldc902/AI-ecosystem/actions/runs/51633906865) and PR run [#51633914413](https://github.com/ldc902/AI-ecosystem/actions/runs/51633914413) both completed successfully for that exact code SHA. The recorded PR run had five jobs passed and 1,443 backend tests. These runs do not verify a later documentation-only commit or prove deployment.
- PR #88 state could not be independently refreshed with the available GitHub read action in this run. The prior canonical record says open/draft; treat that as last recorded state, not a new live confirmation.
- The branch already contains substantial general-purpose execution, income discovery, commercial pipeline, sandbox, product verification, memory and privacy work as documented above. No source-code change was made this session because the available repository actions did not expose a trustworthy current branch-tip SHA plus complete source/diff context for a focused implementation. Avoiding an ungrounded patch protects the existing branch.
- This is a documentation-only change. CI for this new documentation commit is not yet verified.

### Evidence boundary

- No client, funded assignment, authorized external task, accepted deliverable, approved payment or reconciled receipt was verified. New verified income for this session: **$0**.
- No account creation, contract acceptance, applicant attestation, customer contact, external email, spending, crypto, transfer, withdrawal, deployment, sale, license or disclosure of the AI-ecosystem occurred.

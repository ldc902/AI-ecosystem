# eco45 project status

**Updated:** 2026-12-26  
**Active branch:** `eco45`  
**Base branch:** `main`  
**Base revision:** `d3d126b06947a466c59bb6b853ef632149ad9f75`  
**Implementation head covered by this status:** `62e17bd63439a038b7112802eaa15e4702d4101f`

This is the single current progress record. The mandatory [owner directive](direct-instructions-from-the-owner.md) is preserved unchanged and remains authoritative. Earlier dated progress entries have been consolidated into this current status; the full implementation history remains available in Git. The `docs/` directory contains only the owner directive and this canonical progress record.

## Mission and mandatory architecture

Build a general-purpose, self-operating, real-world AI ecosystem—not a task-specific assistant. Each agent must be versatile, able to operate independently and proactively, and able to work with other agents without being locked into a narrow role.

The implementation must continue to satisfy these owner requirements:

- **Plan before action:** analyze the query, evaluate requirements and constraints, establish goals and acceptance criteria, plan strategy, identify prerequisites and risks, then execute and verify.
- **Independent and connected execution:** each agent can run independently or as a connected workflow node with explicit input/output handoff, dependencies, cycle checks and ordered execution.
- **Context continuity:** preserve private session memory, workflow-shared context, run history, checkpoints and direct-successor handoffs while enforcing ownership and participant boundaries.
- **Bounded agent collaboration:** parent agents may create and assign child-agent work within workflow limits, coordinate dependency waves and evaluate specialist results.
- **Two workflow modes:** unsupervised mode may return a completed result at stream end; supervised mode adds independent review and an owner approval/revision gate that routes feedback to the responsible agent.
- **Repository architecture:** agent-private repositories, group repositories, workflow/workspace-shared repositories and a connected-tools repository with appropriate scope and ownership enforcement.
- **Versatile tools:** agents can use approved built-in, MCP and OpenAPI capabilities across research, software, business, finance, media, communications, repositories and workflow operations. Capability labels guide routing; they must not become role restrictions.
- **Permission governance:** discovery is not authorization. Per-agent operation grants, write grants, owner approval, task intent and audit remain distinct. Do not introduce capability restrictions without the owner's prior approval.
- **Verified outputs:** agents should create and test actual deliverables where supported, retain evidence for the exact artifact revision, and report blockers and verification limits accurately.
- **Commercial objective:** support multiple lawful routes to value creation and revenue, not only employment or task marketplaces. Distinguish opportunity, buyer interest, agreement, invoice, pending payment and reconciled received cash.

## Current implemented foundations

- Shared plan-first kernel and agent preflight, tool preflight, runtime capability snapshots and result verification.
- Independent and connected workflows, bounded child-agent delegation, execution leases, idempotent action replay guards, durable checkpoints and workflow session history.
- Agent-private memory and repositories, workflow-shared memory, private product artifacts, group-repository handoffs and repository version history.
- Scoped MCP/OpenAPI tool catalogues, per-agent permissions, explicit write authorization, pending-action approval and revocation paths.
- Product creation and revision, sandboxed Python/Node checks, offline build and document/data validation, and revision-pinned check history.
- Commercial planning, business-model evaluation, owner-attested validation evidence, go-to-market plans, channel measurement, prospect progression, paid-pilot delivery records, invoice workflows and a signature-verified, reversal-aware income ledger.
- Owner-invoked, read-only connector verification for supported GitHub OAuth, Google Workspace OAuth, MCP and OpenAPI connectors. Unsupported connector types remain clearly blocked instead of being probed with generic writes.

## Revision-bound product check evidence integrity

**Implementation commits:** [`ce3fef9`](https://github.com/ldc902/AI-ecosystem/commit/ce3fef99be83b25413d5f36987689b3741260df5) and [`eb6dfad`](https://github.com/ldc902/AI-ecosystem/commit/eb6dfad66a4670caf34250bd868a3f4a232af9b9)

The saved-product check-history tool now classifies each check receipt deterministically against the exact current product revision. A check is marked `current_passed` only when all of the following agree: the agent-tool audit succeeded; the action is one of the supported sandbox checks; product and action identities match in both the audit arguments and result; the fingerprint algorithm is the canonical supported algorithm; recorded and returned artifact fingerprints match the product's current fingerprint; file counts match; the sandbox status is `passed`; and the exit code is exactly integer zero.

The history now reports explicit states for current passes, current failures, current but unverified results, stale checks, legacy records with unknown provenance, and inconsistent evidence. A bounded summary counts those states without turning a stale or incomplete check into a pass. The raw per-check receipt remains available for diagnosis.

Read-only check-history retrieval also validates legacy products without enforcing the current new-write 100-file limit. Existing path, secret-file, per-file-size and total-size validation still applies; this does not relax limits on new product writes or sandbox execution.

Regression coverage:
- twelve cases cover consistent current passes, failed audit status, failed/nonzero results, unavailable checks, stale fingerprints, missing legacy metadata, wrong fingerprint algorithms, inconsistent result fingerprints, mismatched file counts, product identity and action identity;
- the orchestrator history test proves a 101-file legacy product remains readable, a current check is explicitly verified, a prior check is marked stale, and another agent's private check remains excluded.

No database migration, new tool, credential, permission, external service, network access, publication, spending or deployment behavior was added. The change only makes existing sandbox evidence more precise and easier for every agent to interpret.

**Exact-head verification (2026-12-26):**
- Push workflow [#51924712365](https://github.com/ldc902/AI-ecosystem/actions/runs/51924712365) completed successfully for `eb6dfad66a4670caf34250bd868a3f4a232af9b9`. Backend: **1,507 passed, 6 warnings in 85.30 seconds**. SQLite migrations, repeated PostgreSQL migrations, partial-migration recovery, and legacy Alembic-version upgrade all passed. Frontend, sandbox and browser jobs were skipped by the push changed-component filter because this revision changed backend files only.
- Pull-request workflow [#51924719939](https://github.com/ldc902/AI-ecosystem/actions/runs/51924719939) completed successfully for the same exact code head. **All five jobs passed.** Backend: **1,507 passed, 6 warnings in 55.91 seconds**. SQLite/PostgreSQL migration and recovery checks passed; frontend type-check, production build, server/API rewrite smoke, standalone Docker build and container/API proxy smoke passed; isolated sandbox policy test passed (**4 tests in 0.01 seconds**); the real general-purpose-agent-to-sandbox-worker integration passed (**1 test in 5.23 seconds**); and the DNS-pinned public-browser/no-direct-egress check passed.
- The six backend warnings were non-failing warnings. These results verify the code and isolated CI scenarios actually run; they do not establish a production deployment, live customer, independent product demand, or received revenue.

## Whole-project value-delivery readiness

**Implementation commit:** [`8c9eda6`](https://github.com/ldc902/AI-ecosystem/commit/8c9eda67622f6ede3bb3104f844f8aede441e0ec)

The operator readiness endpoint now reports the project's broad value-delivery lifecycle in a dedicated `checks.value_delivery` section, instead of using job-search setup as the nearest proxy for commercial progress.

- **Creation:** saved workspace product/deliverable records.
- **Buyer validation:** owner-attested validation events and positive observations.
- **Market activity:** owner-attested channel measurements and prospect-stage events.
- **Commercial commitment:** owner-confirmed accepted paid-pilot records.
- **Cash realization:** only ledger entries marked received with both provider-signature verification and actual-income verification.
- **Next milestone:** a stage-aware recommendation that advances from deliverable creation through validation, market measurement, buyer engagement, paid-pilot delivery and verified cash.

The summary is counts and evidence-state metadata only. It does not expose product names, buyer identities, prospect references, invoice details, provider identifiers, or credentials. It explicitly warns that record counts do not establish independent demand, unique customers, profitability, completed delivery, or payment; accepted paid pilots are not treated as received cash.

The readiness computation is read-only and uses one aggregate database query. It introduces no migration, connector, credential, permission, external action or deployment change. Stale-schema responses report this section as `not_checked` rather than reading tables that may not exist.

Regression coverage includes:
- pure readiness tests for no activity, accepted pilots without received cash, and the verified-cash evidence stage;
- a database-backed endpoint test seeded with a product, owner-attested validation observation, channel measurement, prospect event and signature-verified received ledger entry;
- existing credential privacy and stale-migration readiness checks.

**Exact-head verification (2026-12-26):**
- Push workflow [#51923550489](https://github.com/ldc902/AI-ecosystem/actions/runs/51923550489) completed successfully for `8c9eda67622f6ede3bb3104f844f8aede441e0ec`. Backend: **1,495 passed, 6 warnings in 78.20 seconds**. SQLite migration, repeated PostgreSQL migrations, partial-migration recovery and legacy-version upgrade passed. Frontend type-check, Next.js production build, server/API rewrite smoke test and standalone Docker/API proxy smoke test passed. Sandbox and public-browser jobs were skipped by the push workflow's changed-component filter.
- Pull-request workflow [#51923555403](https://github.com/ldc902/AI-ecosystem/actions/runs/51923555403) completed successfully for the same exact code head. **All five jobs passed.** Backend: **1,495 passed, 6 warnings in 68.97 seconds**. SQLite/PostgreSQL migration and recovery checks passed; frontend type-check, production build and runtime/container smoke tests passed; isolated sandbox policy checks passed; the real general-purpose-agent-to-sandbox-worker integration passed (**1 test in 3.92 seconds**); and the DNS-pinned public-browser/no-direct-egress check passed.
- The six backend warnings were non-failing warnings. These CI results verify the tested code and isolated checks; they are not a production deployment, live-provider proof, customer acceptance, or proof of received revenue.

## Universal kernel separation: generic execution and task-specific commercial guidance

**Implementation commit:** [`760bcb2`](https://github.com/ldc902/AI-ecosystem/commit/760bcb23e784efb953c553c8b42bdc2e6a889bdf)

- Removed the income-discovery import and conditional prompt injection from `universal_agent.py`. The shared universal contract now contains only cross-task operating principles and remains applicable to every kind of request.
- Kept `build_income_discovery_contract` in the orchestrator's explicit, task-conditional planning context. Income-related requests therefore retain the full broad revenue guidance exactly once rather than duplicating it inside the universal contract.
- Preserved the distinction between the project's commercial objective and the universal agent capability model: agents remain versatile across research, analysis, engineering, creation, communications, business, finance, operations and unfamiliar tasks. Revenue guidance remains an optional task extension, not a role boundary or capability allowlist.
- Updated the universal-agent regression to assert that broad monetization principles remain in the shared contract while the specialized discovery section is not embedded there.
- No permissions, external integrations, database schema, provider credentials, spending authority, external communication or deployment behavior changed.

**Verification boundary:** this is a focused prompt-architecture and regression-test change. The new exact-head CI result is recorded below only after GitHub reports it; prior green workflows for the preceding code head are not represented as verification of this commit.

## Latest implementation: whole-task capability coverage for universal execution

**Implementation commits:**
- Capability coverage aggregation: [`4bb8c06`](https://github.com/ldc902/AI-ecosystem/commit/4bb8c0605c1aea9f989303fc4ea5152523a7e63d)
- Orchestrator execution-context integration: [`f103bd1`](https://github.com/ldc902/AI-ecosystem/commit/f103bd13e3e9bc78928e7510b24771243e257b19)
- Work-unit/domain pair coverage accounting: [`95574ea`](https://github.com/ldc902/AI-ecosystem/commit/95574ea913c293bcdd929aeb41fa5372759ffa98)
- Cross-domain regression scenario and wording correction: [`5c6ab31`](https://github.com/ldc902/AI-ecosystem/commit/5c6ab31b1723fb60a8a99ce7e8211265e81cee97)

The universal agent kernel now receives one aggregate view of capability coverage across the entire task, in addition to the existing per-work-unit tool routes.

- Added `summarize_execution_capability_coverage` and attached its result to `build_execution_capability_routes`.
- The summary reports mapped, partially mapped and capability-gap work units; unclassified work units; work units with recommended tools or discovery options; required/mapped/missing domains; and concrete candidate tool names.
- Coverage is calculated over **work-unit/domain pairs**, not only unique domain labels. If a finance route is available for one work unit but missing for another, the summary preserves that partial gap rather than falsely reporting complete finance coverage.
- Uncatalogued tasks remain visible as unclassified work units. When live connected tool descriptions identify a plausible candidate, the candidate is reported without pretending that a domain label was recognized.
- The orchestrator injects this task-wide summary into the executing agent's live capability context and directs the agent to resolve missing or uncatalogued work by inspecting exact exposed schemas, discovering suitable capabilities, or creating a safe local deliverable.
- The agent is instructed to continue useful independent work while resolving capability gaps and not to declare the task complete until required deliverables have acceptance evidence.
- The summary explicitly distinguishes routing availability from schema suitability, authorization, execution, success and acceptance evidence. It does not grant permissions or change tool visibility.
- Added a regression scenario spanning research, software engineering, finance, customer support and an unfamiliar music-archive transcription task. It verifies partial coverage, candidate discovery for the unclassified task, and truthful evidence boundaries.
- No database migration, new permission, external integration, provider call, publication, communication, purchase, payment, spending or deployment was introduced.

This is a shared kernel/orchestrator improvement: the same whole-task coverage mechanism applies to every agent and every workflow rather than adding a feature for one commercial or professional domain.

## Integrated cross-domain execution and real sandbox regression

**Commits:**
- Initial end-to-end scenario: [202d54f](https://github.com/ldc902/AI-ecosystem/commit/202d54f3cafb4ec1b39ee483c946fca3de3a87bb)
- Normal/real worker test modes: [18ce49a](https://github.com/ldc902/AI-ecosystem/commit/18ce49a3801bc46ede3e864841470acdac7074c4)
- CI worker round-trip: [cd87c84](https://github.com/ldc902/AI-ecosystem/commit/cd87c84192ddb620dcbe90a9b54ed14d0ac1d58c)
- Shared job-directory ownership setup: [4c6ebe2](https://github.com/ldc902/AI-ecosystem/commit/4c6ebe260e90b441a62b2e3a5893eb88d33d8f37)
- Generated JavaScript behavior checks: [6fff67a](https://github.com/ldc902/AI-ecosystem/commit/6fff67a6d308f9957add458b37d2149f00006771)
- Product-revision evidence assertions: [f204109](https://github.com/ldc902/AI-ecosystem/commit/f2041090e758ab1335f1a4cd6251a4cc585c4f57)

The integrated scenario exercises one ordinary research-profile agent across finance, analysis, software construction and verification in a single AgentOrchestrator run:

1. It calculates unit economics from explicit sample assumptions.
2. It creates a five-file browser-product workspace artifact: README, HTML, CSS, application JavaScript and a Node behavior test.
3. It requests a JavaScript syntax check for app.js.
4. After seeing the syntax-check result, it requests execution of app.test.js.
5. The behavior test asserts both the correct-answer and wrong-answer feedback paths.
6. The orchestrator persists the product, tool-action receipts, task-wide capability summary and completion result.

The same test now has two execution modes:

- **Normal backend suite:** retains a deterministic sandbox stub so the large backend suite remains fast and does not require Docker.
- **Dedicated sandbox CI job:** reruns the same orchestrator test with SANDBOX_ENABLED=true, no sandbox mock, and the production queue-backed run_product_sandbox path. A real Docker worker consumes the job from the shared inbox and returns its result through the outbox. The worker is isolated with --network none, a read-only container filesystem, dropped capabilities (only the required UID/GID transition capabilities are restored), no-new-privileges, memory/CPU/PID limits and a bounded temporary filesystem.

The real-worker run passed in CI: **1 test passed in 3.78 seconds**. It confirms the agent-to-backend-to-worker queue round trip and that generated JavaScript was actually parsed and executed by Node inside the isolated worker. The behavior test printed “Quiz behavior checks passed.”

The regression also checks the persisted evidence, not just the response text:

- Both node_check and node_run action records are present and marked executed.
- Both receipts reference the same 64-character SHA-256 fingerprint and the same five-file product revision.
- The fingerprint algorithm and file count match in each action's persisted arguments and result.
- Each result reports a passed status and the separate network-disabled execution environment.
- In real-worker mode, the saved receipts also contain valid worker job IDs.

The task-wide capability summary is verified before the first tool call and in the persisted execution plan. The scenario checks finance, analysis, engineering, games and product domains, mapped routes, live tool recommendations, and the summary's explicit evidence boundary.

**Verification boundary:** this CI scenario executes Node code in the isolated worker; it does not launch a browser to exercise the generated page, validate visual rendering, publish the product, access external providers, or prove production deployment. The frontend app's own production/runtime checks are separately reported below. The sample economics are assumption-based calculations, not market forecasts. No runtime permissions, provider grants, database schema, production configuration, external services, communications, purchases, payments or deployment were changed by this increment.

## Cross-agent product handoff, independent review, and targeted revision

**Implementation commits:**
- Initial builder/reviewer workflow regression: [52c60a5](https://github.com/ldc902/AI-ecosystem/commit/52c60a5e98e9c54fb8aa9fe31472ab4abb2fb629)
- Server-derived, manifest-verified supervisor evidence and metadata-only read receipts: [34534b8](https://github.com/ldc902/AI-ecosystem/commit/34534b8fe823e3f323eec6fcf28f242e94c3cac8)
- Handoff snapshot file-type validation: [16647fa](https://github.com/ldc902/AI-ecosystem/commit/16647fa65644a44802d4f29136dcca001249fc64)
- Assertions that supervisor evidence matches the real snapshot reads: [1b7ae7f](https://github.com/ldc902/AI-ecosystem/commit/1b7ae7fa70c9119df0bbfeba6a0cc24d5a2805cf)
- Diagnostic assertions for missing test-harness results: [f83a839](https://github.com/ldc902/AI-ecosystem/commit/f83a8399b6194fe29dafcac7d116137eba776abb)
- Corrected the orchestrator test's flattened tool-call contract: [0fb08b1](https://github.com/ldc902/AI-ecosystem/commit/0fb08b1cae1d2ed0d867ac15c52698996ee31276)
- Added the missing validator import and pytest fixture injection: [687ba66](https://github.com/ldc902/AI-ecosystem/commit/687ba6680659a49ba4c96719d9878283f1e1c555), [eb1a7b3](https://github.com/ldc902/AI-ecosystem/commit/eb1a7b308876f5516494dbedd798f7171825766f)
- Full resumed builder/re-review cycle: [8af078b](https://github.com/ldc902/AI-ecosystem/commit/8af078b0d037337251622d290e2f341a0ca40d77)
- Queued-run lease claim and fresh QA listing on resume: [5a93363](https://github.com/ldc902/AI-ecosystem/commit/5a933630fd232a3213d95ed9a3feff2c1aae0b56), [92f72a8](https://github.com/ldc902/AI-ecosystem/commit/92f72a8f7d5bd07d1600c0c972b1773ae5124b04)
- Supervisor resume trace and substantive approval-format correction: [4387363](https://github.com/ldc902/AI-ecosystem/commit/438736386f15ce8ef60cc3a578d66785d428177c), [550b4c5](https://github.com/ldc902/AI-ecosystem/commit/550b4c567a4f5c16b8c617e2b7b7866c761fe0a5)

The integrated supervised-workflow regression exercises an ordinary builder agent and an independent QA agent:

1. The builder creates a deliberately defective quiz product in its private product workspace.
2. The builder's run-scoped owner-authorized task explicitly names the product and the exact QA recipient and requests a read-only snapshot handoff.
3. The handoff operation creates an immutable group-repository snapshot with a manifest pinned to the source product revision. Only the builder and named reviewer are members.
4. The QA agent lists the repositories it is authorized to see, then reads the JavaScript source, behavior test and provenance manifest from that snapshot. It identifies the concrete wrong-answer defect from the actual returned source/test contents.
5. The tool-free supervisor receives the QA finding plus server-derived inspection evidence, returns REVISE, and resolves the responsible builder's exact agent ID.
6. The owner decision endpoint queues feedback to that builder only and recomputes the downstream reviewer rather than assigning the reviewer as the direct revision target.

The handoff remains read-only and preserves the original private product. The reviewer is explicitly blocked from directly opening the builder's private product; an unselected workflow member is blocked from reading the group snapshot.

### Evidence integrity and privacy

- Each shared-file read now creates a bounded audit receipt with repository ID, path, offset, byte count, total size, completion flag, file version and SHA-256. File contents are not copied into the read receipt.
- Before including inspection evidence in supervisor context, the server validates the exact group membership, source owner, selected recipient IDs, read-only handoff manifest, artifact revision digest and every stored snapshot file against its manifest hash.
- The server recomputes the snapshot digest and validates that a recipient's read was complete from offset zero, matched the exact file version and matched the immutable manifest hash.
- Only fully read files by the explicitly selected recipient are summarized. Supervisor evidence contains file paths, hashes, counts and agent identities, not private product IDs or source contents.
- The regression checks that the reviewer read app.js, app.test.js and the manifest; that each audit receipt contains metadata only; that the supervisor sees the matching revision and snapshot digests; and that outsider and direct-private-product access remain blocked.

### Resumed revision, independent re-review and final owner approval

The same regression now exercises the entire supervised revision loop, not only the initial revision queue:

1. The owner rejects the first supervisor review and supplies actionable feedback. The decision endpoint queues the workflow with the exact builder ID as the direct target and the downstream QA agent in the recomputation scope.
2. The queued worker claims the run using the production queued-run ID and lease-token contract.
3. The builder updates the **same private product** with the corrected wrong-answer response and runs the behavior test against that updated product revision.
4. The builder creates a second immutable, read-only handoff for the same named QA recipient.
5. QA starts a fresh resumed review, lists the available snapshot, and reads the updated source, behavior test and new provenance manifest. It confirms the new snapshot digest differs from the first revision and the corrected behavior is present.
6. The independent supervisor receives the second server-verified inspection evidence and returns a substantive APPROVE decision. The owner’s final approval completes the same workflow.

The test confirms that the original read-only snapshot remains unchanged, the revised snapshot matches the updated private product, both handoffs target the same selected reviewer, and the second review does not rely on the first approval evidence.

**Execution boundary:** the resumed cycle's product check uses a deterministic sandbox result stub inside the integration test to focus on workflow state, immutable handoff, audit evidence and review routing. The same exact-head CI also passes a separate real Docker-worker round trip that executes generated Node syntax/behavior code in the network-disabled worker; it is not a claim that this entire second-pass review test itself runs its revised product in Docker. No external publication or deployment occurs.

CI success for this regression demonstrates the complete supervised build/revise/re-review/owner-approval workflow in the test harness, while provider-backed actions, external deployment and received income remain outside its scope.
## Recent UI increment: per-agent connector revocation

The connector permission editor now has a confirmation-protected **Revoke all access** action for each agent/service pair.

- The action clears every operation grant for the selected agent and selected connector only; it does not alter other agents or connectors.
- It reuses the existing permission endpoint and revocation path. Invalid pending approvals are revoked and the exact paused workflow can resume through existing recovery.
- The UI warns that a request already in progress may finish; revocation is not misrepresented as cancelling an already-dispatched external request.
- The owner can later restore selected permissions through the existing granular editor.
- Frontend type-check, Next.js production build, runtime/API rewrite smoke, standalone Docker build and Docker container/API proxy smoke all passed on implementation head [`3919cc6`](https://github.com/ldc902/AI-ecosystem/commit/3919cc6fc75d34e3ad950da6dead88ceb2d01e7b) in workflow [#51811640650](https://github.com/ldc902/AI-ecosystem/actions/runs/51811640650), rerun attempt 3. Other jobs in that superseded workflow were cancelled; they are not reported as passed.

## Verification and release state

- Earlier verified implementation head [550b4c5](https://github.com/ldc902/AI-ecosystem/commit/550b4c567a4f5c16b8c617e2b7b7866c761fe0a5) passed push workflow [#51830050239](https://github.com/ldc902/AI-ecosystem/actions/runs/51830050239) and pull-request workflow [#51830055918](https://github.com/ldc902/AI-ecosystem/actions/runs/51830055918). All five PR jobs completed successfully.
- Backend: **1,493 passed, 6 warnings in 84.61 seconds** on push and **1,493 passed, 6 warnings in 58.66 seconds** on the pull-request workflow. This includes the complete resumed builder/re-review/approval integration regression.
- SQLite migrations, repeated PostgreSQL migrations, partial-migration recovery and legacy Alembic-version upgrade passed.
- The isolated sandbox job passed its worker-policy test and the real orchestrator-to-worker product execution scenario (**1 test passed in 4.68 seconds**).
- The isolated public-browser DNS-pinning/no-direct-egress smoke test passed.
- The pull-request workflow's frontend type-check, production build, runtime/API rewrite smoke test, standalone Docker build and container/API proxy smoke test all passed on the exact code head.
- Several earlier iterations of the expanded test exposed test-harness sequencing/format issues and a pre-existing timing-sensitive concurrency assertion. Those test issues were diagnosed and corrected; the exact-head push and PR workflows above both passed in full. Production review-gate validation was not weakened.
- The owner directive remains unchanged. The docs/ directory contains exactly the owner directive and this single canonical progress record; earlier progress records remain consolidated.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against main. It has not been merged or deployed.

CI success demonstrates only the checks actually run. A configured provider is not proof that inference succeeds; a catalogue entry is not proof of authorization; a prototype or interested prospect is not a customer; an agreement or invoice is not received cash. Only trusted, reconciled ledger evidence establishes received income. No production-readiness, live customer, received revenue or deployment claim is made here.
## Portable product revision manifests for run exports

**Implementation commit:** [e46f4b0](https://github.com/ldc902/AI-ecosystem/commit/e46f4b067c5e46efdc91e3dea978e5399207242e)

Run deliverables now package a separate JSON manifest for every saved digital product under `metadata/product-manifests/`. The export includes:

- A stable SHA-256 fingerprint for the exact stored product revision, using `sha256-canonical-json-v1`.
- A per-file manifest with the relative source path, ZIP path, media type, uncompressed byte count, SHA-256 checksum and text/binary storage encoding.
- The canonical representation rules needed to reproduce the same source fingerprint after extracting the ZIP. Binary files are reconstructed using the product store's prefix-plus-standard-Base64 representation; text files are reconstructed as UTF-8.
- The same revision fingerprint in the root run manifest, linked to the portable product manifest.

The handoff and export paths now call one shared `product_revision_sha256` helper. This prevents the independently reviewed read-only snapshot and the owner-downloaded package from silently using different revision-hash algorithms. The new regression reconstructs the exact mixed text/binary source tree from the ZIP, verifies every file's size and checksum, and confirms that the reconstructed fingerprint matches both product-manifest and run-manifest metadata.

The ZIP continues to exclude connector credentials, raw tool-action arguments, resumable execution checkpoints and external asset URLs. No database migration, new permission, external provider action, publication, purchase, payment or deployment was introduced.

**Exact-head verification for `e46f4b067c5e46efdc91e3dea978e5399207242e`:**

- Push workflow [#51832998954](https://github.com/ldc902/AI-ecosystem/actions/runs/51832998954): completed successfully. Backend **1,493 passed, 6 warnings in 59.11 seconds**. Frontend, browser and sandbox jobs were skipped by the changed-component filter because this commit changed backend files only.
- Pull-request workflow [#51833003467](https://github.com/ldc902/AI-ecosystem/actions/runs/51833003467): **all five jobs succeeded**. Backend **1,493 passed, 6 warnings in 65.91 seconds**; SQLite/PostgreSQL migrations and recovery passed; the isolated sandbox policy checks passed; the real orchestrator-to-sandbox-worker product round trip passed (**1 test in 5.29 seconds**); restricted-egress public-browser checks passed; and frontend type-check, production build, runtime/API and standalone-container checks passed.
- The focused product-export regression passed in the backend suite. The independent builder/reviewer/revision regression also remained green.

The owner directive remains unchanged. The `docs/` directory still contains exactly the directive and this single canonical progress record. Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; it is not merged or deployed. These tests verify package construction and integrity, not buyer acceptance, a live product publication or received revenue.

## Remaining production gates

1. Configure real model providers and required integrations, then explicitly verify live credentials and permission grants against the services actually enabled.
2. Complete HTTPS/reverse-proxy and CORS policy, managed secret handling, backups and restore drills, monitoring, retention, incident response and support procedures.
3. Validate supervised review/revision, durable recovery, repository privacy boundaries and bounded delegation under realistic multi-agent load.
4. Measure model/tool cost, queue latency, worker concurrency, sandbox capacity and failure recovery under representative workloads.
5. Complete a fully owner-authorized product-delivery-to-invoice-to-provider-reconciled-payment path before claiming production revenue or enabling unattended external commercial actions.

CI success demonstrates only the checks actually run. A configured provider is not proof that inference succeeds; a catalogue entry is not proof of authorization; a prototype or interested prospect is not a customer; an agreement or invoice is not received cash. Only trusted, reconciled ledger evidence establishes received income. No production-readiness, live customer, received revenue or deployment claim is made here.


## Scheduled execution audit — 2026-12-26

**Owner directive review:** Re-read `docs/direct-instructions-from-the-owner.md` unchanged (blob `1164d257c9d5863977121f2f2809a189baaa44fb`). Its mandatory requirements remain controlling: universal agents, plan-before-action, independent and connected workflows, context/memory continuity, bounded child delegation, supervised and unsupervised modes, private/group/shared repositories, versatile tools, and distinct per-tool authorization.

**Branch and base audit:**
- Confirmed `eco45` exists.
- Canonical base remains `main` at `d3d126b06947a466c59bb6b853ef632149ad9f75`.
- Current implementation head recorded in this status is `8c9eda67622f6ede3bb3104f844f8aede441e0ec`.
- PR #88 is confirmed open, draft and unmerged against `main`; its current head is this `eco45` branch. No merge or deployment was attempted.

**Baseline CI before the latest kernel separation change:**
- Pull-request workflow [#51833003467](https://github.com/ldc902/AI-ecosystem/actions/runs/51833003467) and push workflow [#51832998954](https://github.com/ldc902/AI-ecosystem/actions/runs/51832998954) both completed successfully for the previous code head `e46f4b067c5e46efdc91e3dea978e5399207242e`.
- Those workflows verified the prior code revision only; they are not claimed as exact-head CI for `760bcb23e784efb953c553c8b42bdc2e6a889bdf`. That intermediate revision's initial push/PR runs were cancelled when later branch commits superseded it; exact-head code verification is recorded under the subsequent value-delivery readiness increment below.

**Commercial mission scope:**
- The ecosystem is not a job-search assistant. Employment and contracts are only some lawful routes among professional services, digital products and software, commerce, content and royalties, licensing, paid research and permitted data work, bounties and rewards, affiliate and referral models, resource provision, and other evidence-backed opportunities.
- The core product objective is to let versatile agents identify a viable route, plan and create the required deliverable, validate it, reach a buyer or user through an authorized channel, fulfil the commitment, record acceptance and invoicing, and distinguish pending payment from reconciled received funds.
- Commercial pathways must remain reusable across ordinary agents and workflows. Do not create a job-specific agent, force unrelated tasks into income discovery, or narrow the universal capability model to one route.

**Execution and evidence boundary:**
- Commit [`760bcb2`](https://github.com/ldc902/AI-ecosystem/commit/760bcb23e784efb953c553c8b42bdc2e6a889bdf) separates the universal operating contract from the orchestrator's task-conditional commercial extension, and updates the corresponding regression test.
- No external provider action, application, message, purchase, payment, spending, publication or deployment was performed.
- No active customer, accepted deliverable, approved milestone or reconciled payment is verified. Revenue remains unverified.
- The next implementation target is the reusable end-to-end value-delivery loop across multiple routes: evidence-backed offer qualification, capability-aware creation, artifact validation, authorized buyer/channel engagement, fulfilment and acceptance, invoicing, and provider-reconciled receipt. Each stage must retain its evidence and must not bypass owner approval or the existing authorization model.

This audit records a general-purpose commercial execution direction and makes no production-readiness, live-customer, received-revenue or deployment claim.


## Latest implementation: per-unit acceptance verification for universal execution

**Implementation commits:** [`8c3fdf6`](https://github.com/ldc902/AI-ecosystem/commit/8c3fdf6de3237559b4f562eb21f00afc5011d31f) and [`faf5f63`](https://github.com/ldc902/AI-ecosystem/commit/faf5f6312254f569129612eb599a481f2a3c82aa)

This increment strengthens the ecosystem's reusable execution cycle rather than adding another task-specific capability. A plan may contain both task-wide acceptance criteria and distinct work-unit contracts. Previously, the final verifier enforced the task-wide criteria while the per-unit contracts primarily guided scheduling and delegation. A task could therefore appear globally verified without an explicit check for every planned stage.

The kernel now combines the global acceptance criteria with each valid work-unit acceptance check. Unit checks are namespaced by stable work-unit ID (for example, `work-02: ...`), so evidence for one stage cannot silently stand in for another. The independent LLM verifier and the orchestrator's deterministic enforcement boundary use the same combined contract. The bounded verification capacity is 32 checks, with a 700-character bound per criterion; plans exceeding those limits fail closed rather than silently dropping requirements.

The per-unit execution ledger now records a bounded acceptance-verification state separately from the task-wide verification status. It retains the criterion identity and counts, not raw verifier evidence, tool responses, file contents, or credentials. Work performed after a unit check invalidates that unit's previous acceptance evidence. On resume, a previous verified status is retained only when the same unit objective, expected output and acceptance check still match the stored verification identity. A changed contract, missing check or failed later re-check cannot leave a stale completed status behind. Delegated work remains subject to its own child execution and acceptance review; a parent-level pass does not override an unfinished delegated assignment.

The regressions cover valid multi-stage contracts, all-or-none handling of incomplete contract sets, omission of one unit check despite passing global checks, per-unit evidence-state persistence without raw evidence, evidence invalidation after new work, changed contract identity on resume, failed re-verification after an earlier pass, and the existing delegation acceptance boundary.

**Exact-head pull-request CI for `faf5f6312254f569129612eb599a481f2a3c82aa`:**

- Workflow [#51926582761](https://github.com/ldc902/AI-ecosystem/actions/runs/51926582761) completed successfully on the exact implementation head; all five jobs passed.
- Backend: **1,509 passed, 6 warnings in 59.23 seconds**.
- Frontend type-check, production build, runtime/API smoke checks, isolated public-browser tests, and isolated sandbox-container checks passed.
- The sandbox integration job also passed the general-purpose-agent-to-real-isolated-sandbox-worker round-trip.
- This is code and CI verification only. It does not establish production deployment, live customer acceptance, received revenue, or readiness for unattended external commercial actions.

No new external permissions, email sending, purchase, payment, publication, or deployment was enabled by this increment. The owner directive remains unchanged. The `docs/` directory still contains exactly the owner directive and this single canonical progress record. Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; it has not been merged or deployed.


## Latest implementation: revision-bound product check receipts in the work-unit ledger

**Implementation commit:** [`1625e02`](https://github.com/ldc902/AI-ecosystem/commit/1625e02c18d42c56f09547908804d5c7bb91a828)

The universal work-unit execution ledger now retains a bounded receipt for each saved-product sandbox check. The receipt records only the product reference, supported check action, exact SHA-256 revision, fingerprint algorithm, file count, check state and tool-call reference. It does not copy source files, standard output/error, connector responses, credentials or raw tool payloads into resumable progress.

The receipt uses the shared product-check evidence classifier and distinguishes:
- `passed_for_revision`: the returned check result is consistent with the supported action, exact fingerprint, file count and successful zero exit code;
- `failed_for_revision` and `unverified_for_revision`: the check did not establish a pass;
- `legacy_unknown` and `invalid_evidence`: provenance or identity is missing or inconsistent;
- `superseded`: a later product revision changed the fingerprint, so the prior check no longer validates the latest saved files.

Receipts are retained per work unit across checkpoint resume, including when the check and later product revision occur in different work units. Product source writes, go-to-market pack generation and PowerShell edits now return the product's post-operation fingerprint. A later mutation supersedes older receipts for that product only when the revision digest changes; a no-op update keeps a still-matching check. PowerShell edits invalidate check evidence only when the returned workspace-change record reports an added, modified or removed file. The live execution ledger renders only abbreviated revision metadata and an explicit warning that a superseded pass does not validate the latest revision.

The regressions cover successful, failed, unavailable and inconsistent check results; metadata-only persistence; resume; cross-unit revision invalidation; no-op updates; and PowerShell no-change versus real-change behavior. This extends the prior task-wide and per-unit acceptance gates without requiring software checks for ordinary writing, research, planning or other non-product tasks.

**Exact-head pull-request CI for `1625e02c18d42c56f09547908804d5c7bb91a828`:**

- Workflow [#51928576424](https://github.com/ldc902/AI-ecosystem/actions/runs/51928576424) completed successfully on the exact code head; all five jobs passed.
- Backend: **1,512 passed, 6 warnings in 74.05 seconds**.
- Frontend type-check, production build, runtime/API smoke checks, isolated public-browser checks, and isolated sandbox checks passed.
- The sandbox integration also passed the general-purpose-agent-to-real-isolated-sandbox-worker round-trip.
- These tests verify the code paths and recorded evidence only. They do not establish a production deployment, live customer acceptance, received revenue or readiness for unattended external commercial actions.

No new external permissions, email sending, purchases, payments, publication or deployment was enabled. The owner directive remains unchanged. The `docs/` directory still contains only the owner directive and this canonical progress record. Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; it has not been merged or deployed.


## Product/service delivery and external-connection execution contracts

**Implementation commits:** [c366b41](https://github.com/ldc902/AI-ecosystem/commit/c366b41e0395dbd5783f25f3eb0d4ebc0d720722) and [34e1dd5](https://github.com/ldc902/AI-ecosystem/commit/34e1dd53dec15693848bcce9a4fb5fca3aa4ec0d)

The universal agent contract now adds task-conditioned build and integration instructions when the task explicitly asks to create or materially develop a product/service, or connect an external capability. The contract is part of the shared planning context and is carried into the execution/tool context; it applies to every agent regardless of its display name, role or workflow position.

For product and service creation, agents are directed to:
- build the requested deliverable instead of stopping at a proposal, roadmap, validation bundle, screenshot or marketing pack;
- implement a complete working vertical slice, including the real user flow, behavior, data handling, validation, meaningful error/empty states and persistence where needed;
- create source, critical-behavior tests, sample data, safe example configuration, setup/run instructions and usage documentation for software products;
- create the actual offer, intake, operating procedure, reusable templates, quality checklist, sample finished output and handoff instructions for non-software services;
- use existing creation capabilities for actual media/content assets and distinguish a prompt or plan from the deliverable;
- run behavior-focused checks against the final saved revision, fix failures and accurately describe what the checks covered;
- distinguish a prototype, locally tested product, externally connected product, deployed service, customer-accepted delivery and received revenue.

For external connections, agents are directed to inspect already available tools first; discover suitable services through the official MCP Registry or public OpenAPI catalogue when necessary; connect candidates only through the existing eligibility-checked connection tools; inspect imported schemas and grants; and verify connectivity with a safe read-only call where available. Owner OAuth, secrets, tenant configuration and service-owner approval are not invented or bypassed. When an owner-only step blocks one integration, agents should continue unrelated/local work and clearly mark the integration as unconnected. A connection never grants write permission.

The workspace product-creation tool description was strengthened to explicitly require actual usable deliverables rather than plan-only validation bundles. Regression coverage adds tests for positive and negative product/service-build intent, non-software service deliverables, integration guidance, read-only connection verification and preservation of permission boundaries.

**Exact-head verification for 34e1dd53dec15693848bcce9a4fb5fca3aa4ec0d:**
- Push workflow [#51931532861](https://github.com/ldc902/AI-ecosystem/actions/runs/51931532861) completed successfully. Backend: **1,515 passed, 6 warnings in 72.92 seconds**. Database migration/recovery checks passed.
- Pull-request workflow [#51931537722](https://github.com/ldc902/AI-ecosystem/actions/runs/51931537722) completed successfully; **all five jobs passed**. Backend: **1,515 passed, 6 warnings in 61.70 seconds**. Frontend type-check, production build and Docker/API proxy smoke tests passed; isolated sandbox policy checks passed (**4 tests**); the general-purpose-agent-to-real-isolated-sandbox-worker round trip passed (**1 test in 5.02 seconds**); and the isolated public-browser/no-direct-egress check passed.
- The six backend warnings are non-failing warnings. These CI results verify the prompt/tool contract, regression tests and isolated CI scenarios. They do not prove that agents have now independently created a production service, that a real external customer has used one, that a customer relationship has been established, or that revenue has been received.
- No new external permissions, credentials, email sending, publishing, spending, purchase, payment or deployment behavior was introduced or executed.

The owner directive remains unchanged. Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against main; it has not been merged or deployed.


## Universal agent recovery: verification-guided candidate repair

**Implementation commit:** [`8021780`](https://github.com/ldc902/AI-ecosystem/commit/802178070ff61ccd3897b514fd056b409b71143c)

The shared agent kernel now supports one bounded repair attempt when a text-only candidate fails verification for specific, evidence-grounded reasons.

- The repair is eligible only when the run made no tool calls and has no tool history, the task is not a product/service build or external connection request, and the task text does not request an external state change.
- The verifier must identify concrete `NOT_VERIFIED` acceptance checks with explanatory evidence. Missing verifier rows, contradictory statuses, malformed assessments, and non-specific gaps do not trigger a candidate repair.
- The agent receives the original task, original candidate and verifier findings, and may return one complete revised candidate using only supplied context and existing research evidence. No tools are available in this repair pass.
- The revised candidate is independently verified again through the existing verifier and deterministic acceptance-coverage gate. The kernel adopts it only when the evidence-backed verification quality strictly improves; otherwise it retains the original candidate.
- This does not simulate or retry repository writes, product creation, service connections, deployment, publishing, messages, purchases, payments, or other external effects. Those require the normal tool execution path, task-intent checks, permissions and evidence.

Regression coverage verifies successful repair of an incomplete text answer and verifies that a missing repository commit is not replaced by a text-only claim.

### Exact-head CI verification (2026-12-26)

- Push workflow [#51933029823](https://github.com/ldc902/AI-ecosystem/actions/runs/51933029823) completed successfully for this exact implementation head. Backend: **1,516 passed, 6 warnings in 88.58 seconds**. The isolated sandbox policy and real general-purpose-agent-to-sandbox-worker integration passed; the DNS-pinned public-browser/no-direct-egress check passed. The frontend job was skipped by the push workflow because this was a backend-only change.
- Pull-request workflow [#51933035136](https://github.com/ldc902/AI-ecosystem/actions/runs/51933035136) completed successfully for this exact implementation head; **all five jobs passed**. Backend: **1,516 passed, 6 warnings**. Frontend type-check, production build, container/API runtime smoke tests, isolated sandbox policy, real agent-to-sandbox-worker integration, and public-browser egress checks passed.
- The warnings were non-failing. These runs verify the committed code and isolated CI scenarios, not a production deployment, guaranteed fulfillment of arbitrary requests, live customer use, commercial acceptance or received revenue.

**Capability boundary:** This increment improves recovery for evidence-backed text-only deliverables. It does not yet provide automatic tool-backed remediation for failed software builds, missing external integrations or other multi-step actions. Every agent's practical ability to fulfill a request still depends on the configured model/provider, available tools, task-specific permissions and approvals, required owner credentials, and the resources available to the run. The kernel must complete all feasible and authorized work and report any remaining blockers precisely.


## General-purpose agent execution: bounded recovery from tool failures

**Implementation commits:**
- Initial tool-failure recovery: [`4ca9af5`](https://github.com/ldc902/AI-ecosystem/commit/4ca9af58a29e6dfd8a5d337ed81c9989c4702c73)
- Explicit blocked-action preservation: [`f39c9c6`](https://github.com/ldc902/AI-ecosystem/commit/f39c9c657c009004d1506ae52ead5032bd9650c3)
- Recovery-guidance wording: [`c14fc38`](https://github.com/ldc902/AI-ecosystem/commit/c14fc385890943d09555bffd9b7d8a483d29bfa8)
- Regression assertion alignment: [`62e17bd`](https://github.com/ldc902/AI-ecosystem/commit/62e17bd63439a038b7112802eaa15e4702d4101f)

Every agent now receives result-specific recovery guidance after a failed tool operation, with a bounded recovery-guidance budget of three failure events per agent execution.

- Correctable input or format errors direct the agent to inspect the actual exposed schema, correct the arguments, and make a meaningfully different call.
- Unsuitable or unavailable operations direct the agent to choose another exposed capability or discover a suitable connected service.
- Uncertain external write outcomes direct the agent to inspect the target through a read-only operation before any possible retry; the same mutating invocation is not blindly replayed.
- Explicit permission, authentication, owner-approval, and platform-policy blocks remain hard task blockers. They cannot be converted into completion by a generic verifier response.
- Independent work can continue while a blocked part is preserved for owner action.
- Failed one-call fast-path actions now return to the ordinary agent decision loop instead of being presented as final successful output.
- An earlier ordinary tool error can be cleared from the task status only after complete, evidence-backed verification of every acceptance criterion. The failed attempt remains in the audit history.

Regression coverage exercises correctable input failures, authority/policy blocks, uncertain write outcomes, verification-based recovery, and the safeguard against treating a merge blocked by failing CI as completed.

### Exact-head CI state (2026-12-26)

The current implementation head is `62e17bd63439a038b7112802eaa15e4702d4101f`. Exact-head push workflow [#51934881851](https://github.com/ldc902/AI-ecosystem/actions/runs/51934881851) and PR workflow [#51934885892](https://github.com/ldc902/AI-ecosystem/actions/runs/51934885892) have been created and are queued/in progress. **No passing result is claimed for this head yet.**

On the immediately preceding, superseded head, CI exposed two regression-test issues. A blocked GitHub merge could be incorrectly cleared by an overly permissive test verifier; the kernel now preserves explicit authority/policy blocks. A later run then identified two test wording mismatches; those assertions have been aligned with the actual recovery guidance. The full suite must pass on the current exact head before this increment is considered verified.

This work changes neither agent credentials nor external write permissions. It does not grant new OAuth consent, owner approval, spending authority, publishing authority, deployment permission or message-sending permission. It improves recovery behavior within the capabilities and permissions actually available to each agent.

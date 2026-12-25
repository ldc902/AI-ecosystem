# eco45 project progress

**Updated:** 2026-12-25  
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

## 2026-12-25 implementation: explicit, revision-pinned product handoff

Added a controlled collaboration path that lets an agent share a separate copy of one of its private digital products with explicitly selected successor agents.

- Added the handoff_product_snapshot operation to workspace_group_repository_operation. It creates a new subset group repository containing the source agent and only the selected recipients; every recipient must be both an enabled member of the saved workflow and part of the active run.
- Handoff authorization is tied to the source agent's original task input. The task must explicitly request sharing or handoff, identify the exact private product by name or ID, and identify every selected recipient. The runtime rejects missing or ambiguous intent, cross-agent product IDs, disabled recipients, recipients outside the workflow, duplicate IDs and out-of-range selections.
- The original WorkspaceProduct remains in its owner's private warehouse. The operation copies the exact current file map into an independent group-repository snapshot. It locks and refreshes the source product row while copying so the revision digest and bytes describe one consistent source state.
- Each snapshot includes a reserved __handoff__/manifest.json with the sha256-canonical-json-v1 source revision digest, a snapshot digest, each copied file's SHA-256, byte size and MIME type, and the selected recipient identities. It does not expose the private product ID in the manifest.
- Snapshot repositories are read-only through agent tools and the workspace file-upload endpoint. Authorized recipients can search and read the snapshot and build a separate private derivative; they cannot overwrite, restore, delete or append into the handoff copy.
- Repeated identical handoffs reuse the existing repository. Invocation deduplication includes the source artifact revision, so the same source revision is idempotent while a later source edit can create a new, distinct snapshot. Existing snapshots remain unchanged.
- Reused the existing WorkspaceRepository / WorkspaceRepositoryFile tables and membership enforcement; no database migration was required.
- Added tests for exact product/recipient authorization, private-source ownership, active-workflow membership, recipient-only access despite other workflow participants, manifest/file hashes, immutable snapshot enforcement, idempotent retries, a subsequent source revision producing a different preserved snapshot, durable handoff audit and revision-aware replay suppression.
- Added a two-run orchestrator integration: after the owner publishes the snapshot, a later run containing only the selected successor discovers it from saved workflow membership, reads the snapshot file, and creates an independent private derivative in the successor's own warehouse. The test confirms the original owner product and shared snapshot remain unchanged.

### Verification

- Exact final implementation head [d10ffa9](https://github.com/ldc902/AI-ecosystem/commit/d10ffa9c250c00e76bcdaccfdaa090b197b023a1) passed PR workflow [#51783398904](https://github.com/ldc902/AI-ecosystem/actions/runs/51783398904): all five jobs passed. Backend: 1,451 passed, 6 warnings in 81.87 seconds. SQLite/PostgreSQL migration and recovery, frontend type-check/production/runtime/Docker smoke, isolated sandbox policy and public-browser no-direct-egress checks all passed.
- The exact final code head also passed push workflow [#51783392863](https://github.com/ldc902/AI-ecosystem/actions/runs/51783392863).
- No product was actually shared during this implementation task, no external account or buyer was contacted, no spending or payment occurred, and no deployment was performed. The feature is an internal agent-to-agent handoff primitive, not proof of customer demand, income or production readiness.
- PR #88 remains open as a draft against main; this work has not been merged.


## 2026-12-25 implementation: source-owner-controlled handoff access revocation

Completed the next handoff lifecycle capability identified in the prior engineering priorities.

- Added `revoke_handoff_recipient` to the `workspace_group_repository_operation` tool. The planner now includes explicit intent hints for requests to revoke shared repository or product-handoff access.
- Revocation is limited to the source agent that created the revision-pinned handoff. The caller must remain enabled in the saved workflow and active run; the task must explicitly request revocation and name both the exact handoff repository and the recipient by name or ID.
- The runtime locks and refreshes the group repository, validates the immutable handoff manifest and source-agent provenance, then removes only the named recipient from the repository's membership list. Existing shared-repository authorization checks immediately deny the removed agent, even if that agent remains an enabled workflow participant. The source agent retains access.
- The operation leaves the handoff's file bytes, provenance manifest and source agent's private product unchanged. Repeated revocation is idempotent and returns `already_revoked`; action details are stored in the existing product-action audit.
- No migration, new table or external service was added.
- Added regression coverage for missing revocation intent, non-owner callers, recipient access denial after revocation, retained source-owner access, idempotent retries and preservation of both the snapshot bytes and private source product.

### Verification

- Exact implementation head [`65b8fa6`](https://github.com/ldc902/AI-ecosystem/commit/65b8fa6c2ce1276127f10c782047d568d83a18d3) passed push workflow [#51786285706](https://github.com/ldc902/AI-ecosystem/actions/runs/51786285706): backend **1,452 passed, 6 warnings in 65.09 seconds**. SQLite and PostgreSQL migrations, repeated migrations, partial-migration recovery and legacy-version-table upgrade also passed.
- The same exact head passed the full five-job PR workflow [#51786291266](https://github.com/ldc902/AI-ecosystem/actions/runs/51786291266): backend **1,452 passed, 6 warnings in 62.06 seconds**; frontend type-check, production build, API rewrite and Docker runtime smoke, isolated sandbox policy, and DNS-pinned public-browser/no-direct-egress checks all passed.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; the branch has not been merged or deployed. No real recipient access was changed during implementation, no customer or external account was contacted, and no payment or revenue is claimed.


## 2026-12-25 follow-up: resumed membership, concurrent handoff publication and bounded artifacts

Completed the remaining handoff lifecycle verification items from the prior engineering priorities. This increment changes tests only; handoff runtime logic and database schema are unchanged.

- Added a resumed-run membership regression test. After a handoff is created, the saved workflow removes one selected recipient while a stale execution checkpoint still contains the old participant list. The removed recipient no longer sees the handoff in repository listings and is denied by the authorization path. The source owner and another recipient who was explicitly selected retain access.
- Added a PostgreSQL concurrency integration test using two independent sessions released together. Both requests publish the same product revision to the same recipient set. The source-product row lock serializes the calls: one request creates the snapshot, the second reuses it as `already_shared`, and the database contains exactly one manifest and one shared repository for that publication.
- Added a maximum-size boundary test. A source product containing `MAX_PRODUCT_FILES - 1` files is accepted with its reserved manifest, resulting in the maximum supported shared-file count. The test verifies every copied file's size and SHA-256 and keeps the complete snapshot within the 3 MB repository bound. A source product at `MAX_PRODUCT_FILES` is rejected because the required manifest would exceed the shared-repository file-count cap.
- The PostgreSQL concurrency test is skipped when `CI_POSTGRES_TEST_URL` is not configured; the full CI backend job supplies that variable and executed the test successfully.
- No runtime code, schema migration, new table, provider connection, external account, customer contact, publication, payment or deployment was added or performed.

### Verification

- Exact code head [`492612e`](https://github.com/ldc902/AI-ecosystem/commit/492612ebfe561ea8fa8837ac1a2c63f2049a929d) passed push workflow [#51788761721](https://github.com/ldc902/AI-ecosystem/actions/runs/51788761721): backend **1,455 passed, 6 warnings in 56.54 seconds**. Both PostgreSQL concurrency and the artifact-boundary test passed.
- The same exact head passed full five-job PR workflow [#51788767010](https://github.com/ldc902/AI-ecosystem/actions/runs/51788767010): backend **1,455 passed, 6 warnings in 68.71 seconds**; frontend type-check/production/Docker/API smoke, sandbox policy, and DNS-pinned public-browser/no-direct-egress checks all passed.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; this work is not merged or deployed. Passing CI is not evidence of production readiness or received revenue.

## 2026-12-25 implementation: per-agent connected-tool readiness inventory

Extended the operator-invoked read-only agent tool preflight so it now reports whether each agent has the saved connector configuration and operation grants needed to use connected tools.

- Added `summarize_agent_integration_readiness` to the existing `backend/app/agent_tool_preflight.py` diagnostic. It inventories up to 100 integrations by default (the helper supports an explicit bound up to 500) and evaluates the saved `IntegrationConnection`, `AgentIntegrationAccess`, provider and workspace OAuth records for the selected agent.
- The report classifies connector credentials without returning secret material: provider-backed native services, GitHub's saved provider credential, Google's encrypted workspace OAuth refresh-token record, generic OpenAPI credentials, and MCP registry credential bundles are handled through their existing storage paths.
- Per-connector output includes enabled/connection state, credential state, supported operation count, agent-authorized read operations, separately owner-granted write operations, and blockers such as disabled/disconnected integrations, missing agent grants, unsupported operation inventories or missing/incomplete/unreadable credentials.
- A write operation is counted as authorized only when the agent has the operation in its base allowlist, its explicit write allowlist (or wildcard), and the `allow_write` flag. Discovered write capabilities are not treated as permission to execute them.
- Credential checks are local-only: encrypted values are decrypted only to confirm that a non-empty credential is available and are never included in the result. The summary does not contact remote providers, refresh OAuth tokens, update saved credentials, change permissions, invoke connector tools or execute writes.
- The report explicitly marks its scope as saved configuration and per-agent grants only. It does **not** prove remote service reachability or credential validity with the provider, and it does not verify OAuth scope sufficiency. A connector marked ready by this inventory still requires a separate owner-authorized end-to-end check before use for external work.
- Added three regression tests: MCP read access remains distinguishable from an ungranted write operation; an OpenAPI integration with no required API credential is blocked; and a credential decryption failure is reported without exposing ciphertext or exception details.
- No schema change, migration, new table, external request, customer contact, publication, payment or deployment was introduced or performed.

### Verification

- Exact implementation head [`90acf33`](https://github.com/ldc902/AI-ecosystem/commit/90acf336ab95b9f83eae17752676ff55ab365961) passed full five-job PR workflow [#51790564353](https://github.com/ldc902/AI-ecosystem/actions/runs/51790564353): **all five jobs passed**. Backend: **1,458 passed, 6 warnings**. SQLite/PostgreSQL migrations and recovery, frontend type-check/production/Docker/API smoke, isolated sandbox policy and DNS-pinned public-browser/no-direct-egress checks all passed.
- The first CI attempt on intermediate source head [`0942396`](https://github.com/ldc902/AI-ecosystem/commit/0942396c5aa3c5767373b71819498f73aec157c5) caught escaped quote characters in the generated helper before tests collected. The source formatting was corrected at [`90acf33`](https://github.com/ldc902/AI-ecosystem/commit/90acf336ab95b9f83eae17752676ff55ab365961), and the exact corrected head passed the full PR suite.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; this implementation is not merged or deployed. CI does not establish live provider connectivity, production readiness, buyer demand or received revenue.

## 2026-12-25 follow-up: native-provider readiness and task-scoped media authorization

Extended the connected-tool readiness work to validate native provider configuration and align image/animation generation with the kernel's task-scoped generation permission class.

- Native plugin readiness now resolves the registered `NativeServiceDefinition` and its configured provider, checks that the provider exists and is enabled, decrypts the saved credential only to confirm it is usable locally, and runs the plugin's provider-support validator against the saved provider type and API base URL.
- Native readiness now distinguishes missing credentials, disabled providers, unreadable/incomplete credentials, unsupported native-service registrations and invalid provider configuration. This catches a stale enabled/connected integration card when its underlying provider has been disabled, its key is missing, or its endpoint no longer matches the plugin's official host configuration.
- This native check remains local-only. It does **not** send a request to the provider, prove that the remote credential is accepted, test quota/billing, validate OAuth scopes, or establish service availability.
- Reclassified the OpenAI image and animated-GIF operations as `generate`, matching the existing task-scoped fal.ai video operation. The readiness report now exposes authorized `generate` operation IDs and counts separately from read operations and persistent write operations.
- The persistent write boundary is unchanged: operations classified as write/update/delete require the agent's explicit operation allowlist, write-operation grant and `allow_write` flag. The `generate` class is separate; it is exposed only when the original user task explicitly requests the corresponding media type.
- The kernel now applies the same media-specific intent check to image, animation and video capabilities before exposing them and again during dispatch. Negative media instructions such as "video, not an image" are respected, so a negated media type does not authorize the wrong generator.
- Added readiness regressions for usable native credentials, disabled providers behind stale connection cards, unapproved provider endpoints and missing API keys. Added media-intent regressions for positive image/GIF/video requests, explanatory references without a creation request, and competing/negated media types. Updated the permission catalogue test to expect task-scoped `generate` for OpenAI image/GIF operations.
- No schema or migration change was required. No provider request, OAuth refresh, write action, email, buyer contact, publication, spending, payment or deployment was performed.

### Verification

- Exact final implementation head [`f663908`](https://github.com/ldc902/AI-ecosystem/commit/f6639080159e54e50b78d351bee9fbd265b0eaa6) passed full PR workflow [#51796151321](https://github.com/ldc902/AI-ecosystem/actions/runs/51796151321): **all five jobs passed**. Backend: **1,474 passed, 6 warnings**. SQLite/PostgreSQL migrations and recovery, frontend type-check/production/Docker/API smoke, isolated sandbox policy and DNS-pinned public-browser/no-direct-egress checks all passed.
- The exact implementation head also passed push workflow [#51796145460](https://github.com/ldc902/AI-ecosystem/actions/runs/51796145460).
- The backend regression run exposed and corrected two issues before final verification: the old permissions test still expected image generation to be a persistent write, and the initial negated-media regex contained double-escaped whitespace/word-boundary sequences. The final checked source uses the intended regex boundaries, and all media-intent cases passed in the exact-head suite.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; this work is not merged or deployed. The local provider validator is not proof of live provider connectivity, production readiness or received revenue.

## 2026-12-25 follow-up: Google OAuth scope and token-expiry readiness

Extended the existing per-agent connected-tool readiness inventory to distinguish the saved Google OAuth grant, refresh credential and cached access-token lifetime instead of treating a decryptable refresh token as the complete readiness signal.

- The read-only inventory now compares the persisted provider-returned `granted_scopes` with the native Google Workspace connector's required Gmail read-only and Drive read-only data scopes.
- Missing required data scopes are listed explicitly as `oauth_missing_scopes` and add the blocker `oauth_scopes_insufficient`. The diagnostic does not assume that a connected account card or an encrypted credential implies the required OAuth grant.
- Refresh credential availability remains a separate `credential_state`. The encrypted credential is only decrypted locally to confirm that a refresh token exists; no token or secret material is returned.
- Cached access-token lifetime is reported independently as `valid`, `refresh_due` (inside the same 90-second safety window used by the token client), `expired`, or `unknown`. An expired cached access token does not by itself block local readiness when the saved refresh-token grant exists, because the normal Google client refreshes it when an operation is actually invoked. A missing refresh token remains blocked.
- The report includes the expiry timestamp where available and continues to declare that external connectivity was not tested. A local scope/credential check does not establish that Google still accepts the refresh token, that the user has not revoked it, or that remote APIs are available.
- Added four regressions: missing Drive scope blocks; an expired access token with a saved refresh token remains locally ready but is marked expired; missing expiry metadata is shown as unknown without falsely blocking an otherwise valid refresh grant; and missing refresh token blocks even when scopes are present.
- No schema or migration change was required. The diagnostic performs no OAuth refresh, network request, permission change, connector execution, email action, external write, publication, payment or deployment.

### Verification

- Exact implementation head [`d3e7e3c`](https://github.com/ldc902/AI-ecosystem/commit/d3e7e3c62988c84d2d6938c906550f3b50c7832d) passed full five-job PR workflow [#51799224107](https://github.com/ldc902/AI-ecosystem/actions/runs/51799224107): **all five jobs passed**. Backend: **1,478 passed, 6 warnings in 91.59 seconds**.
- The same exact implementation head passed push workflow [#51799219976](https://github.com/ldc902/AI-ecosystem/actions/runs/51799219976): backend **1,478 passed, 6 warnings in 63.85 seconds**. SQLite/PostgreSQL migration application, repeated migration idempotency, partial-migration recovery and legacy Alembic-version upgrade passed.
- The full PR run also passed Next.js type-check/production/runtime smoke, isolated sandbox-container policy smoke and isolated public-browser/no-direct-egress checks.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; the change is not merged or deployed. No live OAuth refresh, remote provider validation, production deployment, customer transaction or received revenue is claimed.

## Next engineering priorities

1. Add an explicit owner-invoked, read-only remote verification path for selected OAuth, MCP and OpenAPI connectors. It must use only the selected agent's granted read operations, avoid token refresh unless the owner explicitly invokes that check, and never execute writes.
2. Validate supervised review/revision, durable recovery, private/shared repository boundaries and bounded delegation under realistic multi-agent load.
3. Complete production infrastructure, observability, secret management, backups and restore drills, retention and load/concurrency validation.
4. Demonstrate an owner-authorized delivery-to-reconciled-payment path before claiming revenue or enabling unattended external actions.


## 2026-12-25 scheduled audit: income evidence and exact-head verification

### Income evidence (public sources rechecked 2026-12-25)

No new outreach, application, acceptance, completed work, client acceptance, payment approval, payment initiation or receipt was established in this audit. The Gmail profile lookup returned an empty profile object, so the connected sender identity could not be independently resolved. Mailbox search and draft listing worked. No outbound email was sent.

Opportunity states remain separate:

| Lead | Lead evidence | Outreach | Application | Acceptance | Work completed | Client acceptance | Payment approved | Payment initiated | Funds received |
|---|---|---|---|---|---|---|---|---|---|
| Testlio | Official freelancer programme | Existing inquiry sent 2026-12-21; support replied 2026-12-22 with holiday delay through 2026-12-31 and asked not to open duplicate tickets | No | No | No | No | No | No | No |
| Mindrift | Official contributor and payment documentation | No | No | No | No | No | No | No | No |
| Outlier | Official contributor FAQ | No | No | No | No | No | No | No | No |
| uTest | Official tester and direct-bank payout documentation | No | No | No | No | No | No | No | No |
| Tester Work | Official payment policy updated 2026-12-20 | No | No | No | No | No | No | No | No |
| OpenTrain AI | Official job board and trainer payout documentation | No | No | No | No | No | No | No | No |

Key current source facts and constraints:

- Testlio's payment guidance updated 2026-11-04 says tasks must be reviewed and approved; payments are issued weekly via Payoneer or PayPal. Existing support explicitly requested no duplicate inquiry while its holiday delay runs through 2026-12-31. Sources: https://support.testlio.com/support/solutions/articles/39000006883-get-paid and existing Gmail thread for the 2026-12-21 inquiry / 2026-12-22 support reply.
- Mindrift's official payment structure says only completed and accepted tasks are paid, twice monthly; partner fees and minimums vary. Source: https://mindrift.zendesk.com/hc/en-us/articles/16401667983260-Payment-structure
- Outlier's official FAQ says payments are weekly Tuesday via PayPal, AirTM or ACH after onboarding and work. Source: https://outlier.ai/faq
- uTest's official support says direct bank transfer powered by Wise is available only in supported profile locations, is paid in local currency, and runs twice monthly. Wise may charge transaction/conversion costs; the account holder must check actual terms before setup. Sources: https://support.utest.com/csp/csp/csp?id=kb_article_view&sysparm_article=KB0010036 and https://support.utest.com/csp?id=kb_article_view&sys_kb_id=ff35df6d3bc526107a6bfd0eb3e45ac7
- Tester Work's 2026-12-20 payment policy says payouts are USD via PayPal, Upwork or Wise bank transfer, after approved test work; fees may apply and availability varies. It is not a no-fee route unless the actual payment terms confirm otherwise. Source: https://gathelp.zendesk.com/hc/en-us/articles/360010734739-Tester-Work-s-Payment-Policy
- OpenTrain's current trainer docs say payouts go through Stripe-hosted setup to a bank account; job eligibility, payout-country support and identity/tax/bank onboarding are separate checks. Its current remote jobs board is a lead source, not evidence of a matching accepted job. Sources: https://www.opentrain.ai/jobs/remote/ and https://www.opentrain.ai/docs/trainers/payments-payouts/

The Payoneer account-information notice in Gmail remains an owner-only onboarding blocker. It is not a payout or receipt. No verification code, link, identity data, tax data or bank data was used or copied into project records. No account setup or fee was performed.

### Gmail status

Mailbox search and draft listing succeeded. Gmail profile resolution returned no identity fields. Therefore sender identity remains unverified and no outreach or follow-up was sent. The existing Testlio holiday-delay instruction was respected. Owner notification is handled in a separate Gmail draft; draft existence must be verified in Gmail, not inferred from this document.

### Exact eco45 code-head CI verification

- Active branch head at audit: `fded851af94af54dc2c0e6da6873fb1491cac71b`.
- Base: `main` at `d3d126b06947a466c59bb6b853ef632149ad9f75`.
- Compare: 281 commits ahead, 0 behind.
- PR #88 remains open, draft, unmerged; 281 commits and 64 changed files.
- Exact-head PR workflow #51799756403 completed successfully. All five jobs passed: component detection; backend tests; Next.js typecheck/production/runtime; isolated public-browser smoke; isolated sandbox-container smoke.
- Backend log: **1,478 passed, 6 warnings in 83.22 seconds**. Warnings included a SQLAlchemy deprecation, Node punycode deprecation, and CI database locale/trust/expected concurrency diagnostic output; the job concluded successfully.
- Full run: https://github.com/ldc902/AI-ecosystem/actions/runs/51799756403
- Exact commit: https://github.com/ldc902/AI-ecosystem/commit/fded851af94af54dc2c0e6da6873fb1491cac71b
- This is code-head validation. The progress-document update itself triggers another CI run; that new run must be inspected independently. No production deployment, live OAuth verification, paid provider call, buyer transaction or received revenue is claimed.

### Current release boundary

The branch contains substantial implementation work, including product artifact revision fingerprints and check history, cross-session private product recovery, privacy-safe shared verification receipts, native-provider configuration readiness, task-scoped media generation authorization, and local Google OAuth scope/token-expiry diagnostics. These checks do not prove remote provider acceptance or production availability. PR #88 is not merged or deployed. The canonical owner directive remains unchanged and is the only mandatory directive document. This remains the single current progress record.
## 2026-12-25 follow-up: owner-invoked read-only connector verification

Added a protected backend API for an owner to verify one selected agent's already-granted read access against a remote connector. This closes the gap between local saved-configuration diagnostics and an actual, deliberate provider check, without giving the agent any new permission.

- Added `POST /api/v1/integrations/{integration_id}/verify`. The request identifies an existing agent and, for OpenAPI only, one exact operation ID. The endpoint requires a configured workspace application key supplied as a bearer token; it fails closed when no key is configured or the supplied key does not match.
- Before any remote request, the endpoint confirms that the selected agent and integration are enabled and that the agent already has an integration access record. It derives permitted operations from the current integration catalogue and the agent's saved `allowed_operations`; it never consults or changes `allow_write` to acquire read access.
- **GitHub:** uses the existing authenticated-user `GET /user` check only when the selected agent has the `check_connection` read grant. The account login and API payload are discarded and not returned.
- **Google Workspace:** checks only the service(s) already granted to the selected agent. A Gmail read grant checks the limited profile endpoint; a Drive read grant checks the limited About endpoint using a field mask. The matching persisted OAuth scope is required before the call. An access-token refresh can occur only as part of this explicit owner-invoked check; rotated credentials are committed before the API probes, and token material is never returned. An agent granted only Drive does not need a Gmail read grant, and vice versa.
- **MCP:** performs the stored-protocol initialization/discovery and `tools/list` handshake, then compares remote tool names with the saved, conservatively classified read-only tools the selected agent is permitted to use. It does not execute `tools/call` or any remote tool.
- **OpenAPI:** requires an explicitly selected, existing, already-granted `GET` operation with no required parameters and no JSON request body. The verifier supplies no arguments and returns only the HTTP status; it discards the remote response body. Other methods and input-dependent operations are rejected before network access.
- Unsupported connector types and connectors without an eligible read grant are reported as blocked. Remote failures return a bounded failure category rather than raw response content, credentials or provider identity.
- Every attempted check is recorded in the existing `AgentToolAction` audit trail with the selected agent, connector, verification mode, status and a minimal result code. The connector health-check timestamp/error is updated. Credentials, remote response bodies and account identities are omitted from both the API result and the verification audit summary.
- Added regression coverage for application-key enforcement, per-agent grant enforcement, GitHub identity redaction, OpenAPI GET-only/no-required-input behavior and response-body suppression, MCP discovery without tool execution, Google scope checking, single-service grant behavior, limited Google endpoints, token-rotation reporting and redaction.
- No new table or migration was required. The verification API has been added to the backend; no UI action has yet been added. No remote provider check was invoked during this development task: all new provider paths were exercised with mocked responses. No live credentials were refreshed or remotely validated, no external write/email/publication/payment/deployment occurred, and no revenue is claimed.

### Verification

- Exact implementation head [`8a7e5b6`](https://github.com/ldc902/AI-ecosystem/commit/8a7e5b65f43011922b1f3dbb795f785869356348) passed full five-job PR workflow [#51806817787](https://github.com/ldc902/AI-ecosystem/actions/runs/51806817787): **all five jobs passed**. Backend: **1,491 passed, 6 warnings in 56.29 seconds**.
- The same exact implementation head passed push workflow [#51806811521](https://github.com/ldc902/AI-ecosystem/actions/runs/51806811521): backend **1,491 passed, 6 warnings in 87.54 seconds**. SQLite/PostgreSQL migration, repeatability and recovery steps passed.
- The full PR workflow also passed Next.js type-check/production/runtime/Docker smoke, isolated sandbox policy smoke and isolated public-browser/no-direct-egress smoke.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; this work is not merged or deployed. Mocked integration tests establish adapter behavior, not real remote availability or provider credential acceptance.

## Next engineering priorities

1. Add an owner-facing UI action and safe per-connector result display for the new verification endpoint, without introducing auto-checks or widening agent grants.
2. Add provider-specific verification adapters for any connected service types still unsupported, preserving read grants, bounded responses, secret redaction and explicit owner invocation.
3. Validate supervised review/revision, durable recovery, private/shared repository boundaries and bounded delegation under realistic multi-agent load.
4. Complete production infrastructure, observability, secret management, backups and restore drills, retention and load/concurrency validation.
5. Demonstrate an owner-authorized delivery-to-reconciled-payment path before claiming revenue or enabling unattended external actions.
## 2026-12-25 follow-up: owner-facing connector verification controls

Added the frontend controls for the owner-invoked read-only connector verification API introduced in the preceding increment.

- Each supported connected-service card now includes a **Verify live read access** panel. It is available for GitHub OAuth, Google Workspace OAuth, MCP, and OpenAPI integrations; built-in generators and unsupported OAuth connector types are not presented with a verification action.
- The panel lists only enabled agents with a saved read grant for at least one currently catalogued read operation. It does not edit or expand grants. OpenAPI requires the owner to select one granted GET operation explicitly; the API still rejects operations that require path/query inputs or a request body.
- Verification is manual only. No background polling, mount-time calls, or automatic remote checks were added. The control is enabled only when the application reports that a workspace owner key is configured and a key is available in the current session.
- Results show a bounded status, result code, message, selected operations, HTTP status information, missing OAuth scopes, safe MCP inventory counts, and check time/duration. Provider payloads, credentials and account identities are not displayed.
- Added a typed frontend API client method and responsive UI styles. The existing backend remains the authority for agent grants, connector-specific scope requirements, read-only enforcement and secret redaction.
- No new backend mutation, database migration, provider call, external write, outreach, publication, payment or deployment was performed in this UI increment. A visible control does not establish that any live provider credentials are valid; an owner must explicitly run the check.

### Verification

- Exact implementation head [`f7f8af0`](https://github.com/ldc902/AI-ecosystem/commit/f7f8af04ceb44ac2b70cc14ffd35d65b12762fe7) passed full five-job PR workflow [#51809979372](https://github.com/ldc902/AI-ecosystem/actions/runs/51809979372): **all five jobs passed**. Backend: **1,491 passed, 6 warnings in 66.48 seconds**.
- The same implementation head passed push workflow [#51809974460](https://github.com/ldc902/AI-ecosystem/actions/runs/51809974460), including frontend type-check, production build, standalone Docker runtime and API proxy smoke.
- PR checks passed Next.js type-check/production/runtime/Docker smoke, isolated sandbox policy smoke and isolated public-browser/no-direct-egress smoke; migrations and backend tests also passed.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; the branch is not merged or deployed.

## Next engineering priorities

1. Add provider-specific verification for connected services still unsupported by the read-only verification API, without allowing generic mutation probes.
2. Add stronger UI-level regression coverage for manual invocation, unavailable owner key, agent read-grant filtering, OpenAPI selection and safe result rendering.
3. Validate supervised review/revision, durable recovery, private/shared repository boundaries and bounded delegation under realistic multi-agent load.
4. Complete production infrastructure, observability, secret management, backups and restore drills, retention and load/concurrency validation.
5. Demonstrate an owner-authorized delivery-to-reconciled-payment path before claiming revenue or enabling unattended external actions.

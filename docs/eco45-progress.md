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

## Verification and release status

- Before this implementation, exact branch head `db1a94f87d26568871d7448a9ccf2ae52c2d98cf` passed both the push workflow [#51617765973](https://github.com/ldc902/AI-ecosystem/actions/runs/51617765973) and pull-request workflow [#51617776315](https://github.com/ldc902/AI-ecosystem/actions/runs/51617776315). The prior exact-head workflow on parent `926cb90ca1b471df49bf27c289429ada5a6e6a17` passed all five jobs, with 1,436 backend tests passing.
- This implementation adds an integration test that checks stale-versus-current revision results, agent-readable history, ownership isolation, and read-only behavior. The first CI attempt exposed a test-fixture assumption about an optional tool-history `name` field; the fixture was corrected to use the guaranteed tool-message role in commit [`33b317e`](https://github.com/ldc902/AI-ecosystem/commit/33b317e1bb4a0aa2bd0c547ef5645f83b49df806). No production runtime fallback or permission boundary was weakened.
- Exact corrected-head push workflow [#51619319014](https://github.com/ldc902/AI-ecosystem/actions/runs/51619319014) completed successfully: backend **1,437 passed, 6 warnings in 50.94 seconds**, SQLite/PostgreSQL migrations and recovery checks passed, and sandbox-container and public-browser isolation jobs passed. Frontend jobs were skipped by the push changed-path filter.
- Exact corrected-head pull-request workflow [#51619327657](https://github.com/ldc902/AI-ecosystem/actions/runs/51619327657) completed successfully with **all five jobs passed**: affected-component detection; backend and database migration/recovery checks; frontend type-check, production build, runtime/API rewrite and standalone Docker smoke; DNS-pinned browser/no-direct-egress smoke; and isolated sandbox-container policy smoke. Backend: **1,437 passed, 6 warnings in 64.88 seconds**.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open as a draft against `main`; it has not been merged. No production deployment or live commercial transaction was performed.

## Production gates and evidence boundaries

Before production use, configure and verify real model providers and required OAuth/integrations; establish managed secrets, HTTPS/reverse-proxy policy, exact CORS, backups and restore drills, monitoring, retention, load/concurrency and recovery testing, supervised approval procedures, and provider-specific signed payout/webhook reconciliation. Verify platform terms, deployment capacity, abuse controls, support and cost limits.

A successful local/CI check proves only its declared scope. A configured provider does not prove inference succeeds; a tool catalog entry does not prove authorization; a saved prototype does not prove buyer demand; an opportunity, agreement, contract or invoice is not received cash. Only trustworthy reconciled ledger evidence establishes received income. No production-readiness or revenue claim is made here.

## Next engineering priorities

1. Exercise complete agent workflows that create a private digital product, run relevant checks, retrieve check history after a later file revision, and preserve handoff context across sessions.
2. Close provider/OAuth/MCP/OpenAPI setup gaps with real credentials and repeatable owner-authorized end-to-end checks.
3. Validate supervised review/revision, durable recovery, private/shared repository boundaries and bounded delegation under realistic multi-agent load.
4. Demonstrate an owner-authorized delivery-to-reconciled-payment path before claiming revenue or enabling unattended external actions.

# eco45 project progress

**Updated:** 2026-12-24  
**Active branch:** `eco45`  
**Base branch:** `main`  
**Base revision:** `d3d126b06947a466c59bb6b853ef632149ad9f75`

This is the sole current project-progress record for `eco45`. The mandatory [owner directive](direct-instructions-from-the-owner.md) is preserved verbatim and remains authoritative. Superseded progress snapshots and historical session notes have been consolidated out of this record; implementation history remains available in Git.

## Project objective and architecture

Build a real, general-purpose, self-operating multi-agent ecosystem—not a job-search-only tool. Each agent must be able to accept unfamiliar tasks, analyze/evaluate/plan/choose a strategy before acting, select from its actual runtime capabilities, execute and verify deliverables, preserve context, and report evidence and blockers. Capability labels are routing hints, not role restrictions.

The owner requirements are represented in the current architecture:

- **Independent and connected agents:** agents can execute alone or in directed workflows; upstream task/context/result handoffs, explicit dependencies, cycle checks and ordered execution are supported.
- **Plan-first execution:** the kernel requires goal, acceptance criteria, context, prerequisites, ordered strategy, risks/permissions and verification. Plans can contain up to eight work units with inputs, outputs, checks and dependency waves.
- **General-purpose capability routing:** each run exposes the agent's actual permission-filtered built-in and connected MCP/OpenAPI tool schemas. Task-fit ranking and live operation-description matching help surface newly connected capabilities. Missing capabilities can trigger service/API discovery; discovery does not grant authorization.
- **Autonomy and collaboration:** bounded parent/child delegation, specialist acceptance checks, saved workflow state, worker leases, retries and concurrency guards are implemented. Unsupervised mode is the default; supervised mode adds independent review and a user approval/revision gate.
- **Memory and repositories:** private agent memory/repositories, shared workflow memory, group/workspace/user-shared repositories, versioned files, run history and handoff context are implemented with ownership and scope checks.
- **Connected tools:** MCP and OpenAPI operations are catalogued and granted per agent. Read/write access, explicit task intent, owner approval and action audit remain separate checks.
- **Product and creation capabilities:** agents can create private websites, web applications, games, dashboards, APIs, utilities, software, documentation and other digital-product artifacts; connected image/video/audio providers are available when configured and authorized.
- **Commercial pathways:** business-model evaluation, private validation bundles, go-to-market plans, owner-attested buyer evidence, channel tracking, prospect-to-pilot linkage, income qualification, invoices and a reversal-aware payout ledger support multiple commercial routes. Employment and paid tasks are one optional route among product, service, software, licensing, commerce, partnership and other lawful income models.

## 2026-12-24 implementation: isolated HTML product validation

Added an `html_check` action to the existing product sandbox and exposed it through the agent's `run_workspace_product_check` tool.

- An agent can check one selected `.html`/`.htm` page or omit the path to inspect every HTML page in its private product.
- The checker reports duplicate element IDs, missing local `src`/asset references, missing local HTML page links, and local references that attempt to escape the product workspace.
- It warns about missing document type declarations, missing page titles and image elements without an `alt` attribute. These are practical structural/accessibility signals, not a claim of full standards validation.
- The check uses Python's standard-library HTML parser over files already saved in the product. It does not run page scripts, start a browser, download dependencies, make network requests, publish content or change tool permissions.
- The backend and isolated runner both validate that `html_check` is a supported action. The action runs in the existing disposable, network-disabled sandbox after per-job UID/GID demotion and resource limits.
- Added regression tests for valid multi-page sites and local assets, duplicate IDs, missing assets, accessibility/document warnings, traversal attempts, selected-page checks and backend action registration.

## Verification and release status

- The pre-change documentation head `37036460439cbb9fe8988fbc5a8abb52d1c52c01` passed [CI run #51586316405](https://github.com/ldc902/AI-ecosystem/actions/runs/51586316405): all five jobs succeeded; backend 1,402 tests passed with 6 warnings, plus database migration/recovery, frontend production/type/runtime, sandbox and browser-egress checks.
- Added `eco45` to the CI workflow's push-trigger branch list; before this correction, `eco45` was included in pull-request triggers but omitted from direct-push validation. The workflow file's affected-component filter enables backend, sandbox, frontend, migration/recovery and isolation checks for this branch head.
- Exact implementation head `1883d80e319e235315f699eb253866d906d6af1f` passed [push CI #51588100812](https://github.com/ldc902/AI-ecosystem/actions/runs/51588100812) and [PR CI #51588106578](https://github.com/ldc902/AI-ecosystem/actions/runs/51588106578). Both workflows succeeded. Backend: **1,407 passed, 6 warnings in 57.43 seconds**; SQLite/PostgreSQL migrations and recovery passed; isolated sandbox container smoke and DNS-pinned public-browser/no-direct-egress checks passed. Frontend was skipped by changed-path filters because no frontend files changed.
- Pull request [#88](https://github.com/ldc902/AI-ecosystem/pull/88) is open as a draft against `main`; it has not been merged or deployed.

## Production gates and evidence boundaries

Before production use, configure and verify real model providers and required OAuth/integrations; establish managed secrets, HTTPS/reverse proxy, exact CORS, backups and restore drills, monitoring, retention, concurrency/load and recovery testing, human approval flows, and provider-specific signed payout/webhook reconciliation. Verify platform terms, deployment capacity, abuse controls, operational support and cost limits.

Readiness and preflight commands validate only their documented scope. A configured provider is not proof that inference succeeds; a tool catalog entry is not proof of authorization; a saved prototype is not proof of buyer demand; an opportunity, contract, invoice or forecast is not received income. Only trustworthy reconciled ledger evidence can establish received cash. No current revenue or production readiness is claimed by this record.

## Next engineering priorities

1. Expand general-purpose artifact creation and verification across websites, applications, games, documents, APIs, media and service workflows, using reusable sandboxed tools rather than task-specific agent roles.
2. Close production integration gaps with real provider credentials, scoped OAuth/MCP/OpenAPI connections and repeatable end-to-end checks.
3. Validate supervised review/revision, durable recovery, repository isolation and bounded delegation under realistic multi-agent load.
4. Prove a complete owner-authorized commercial delivery-to-reconciled-payment path before claiming revenue or enabling unattended external actions.


## 2026-12-24 implementation: local download and fragment validation

Extended the isolated HTML checker after reviewing its first successful CI run.

- File links from anchor elements are now checked for any explicit file extension, not only .html and .htm. This includes downloadable PDFs and other local file assets while leaving extensionless client-side application routes alone.
- Same-page fragments (for example, section anchors, including query-plus-fragment links) are checked against element IDs and named anchors in the current document.
- Cross-page HTML fragments are checked against IDs and named anchors in the target page. Parsed fragment targets are cached per resolved file to avoid reparsing the same target repeatedly.
- External URLs and non-HTTP schemes such as mailto: remain outside the local filesystem check. No external request is made.
- Added regression tests for present/missing download links, same-page fragments, cross-page fragments and query-plus-fragment links.

The new fragment/download-link improvement is pending CI validation against its exact commit. The previously successful #51588100812/#51588106578 results apply to the prior HTML-check version, not this follow-up.

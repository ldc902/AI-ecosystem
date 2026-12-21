# eco45 project progress

**Updated:** 2026-12-21  
**Active branch:** `eco45`  
**Base branch:** `main`  
**Base revision:** `9c74958e5ee49bb154ede4253248ccf1b5c19180`

This is the sole current project-progress record for eco45. The mandatory [owner directive](direct-instructions-from-the-owner.md) is preserved verbatim and remains authoritative. Superseded progress records are removed from this branch; implementation history remains available in Git.

## Branch initialization and verified baseline

- Created `eco45` directly from the current `main` branch at `9c74958e5ee49bb154ede4253248ccf1b5c19180`.
- Confirmed that eco44 pull request [#86](https://github.com/ldc902/AI-ecosystem/pull/86) is **merged**, with merge commit `9c74958e5ee49bb154ede4253248ccf1b5c19180`. The previous eco44 progress record contained a stale statement that the PR remained a draft; the merged repository state is authoritative.
- The latest eco44 code revision recorded in the merged progress history, `a35e75b535c03792649b698e0b3a8aa53d5614ea`, passed the full PR CI run [50767738420](https://github.com/ldc902/AI-ecosystem/actions/runs/50767738420): 1,218 backend tests passed with 6 warnings, plus migration/recovery, browser-egress isolation, sandbox policy, frontend type-check/build, Next.js API runtime, Docker image and API proxy checks. This is inherited eco44 validation, **not a fresh eco45 CI result**.

## Existing system capabilities carried into eco45

The merged baseline includes a general-purpose agent kernel; mandatory analyze/evaluate/plan/strategize/execute/verify stages; independent and connected workflows; bounded child-agent delegation; durable workflow context, memory and checkpoints; supervised and unsupervised workflow modes; private and shared repositories; scoped connected tools; execution audit trails; and structured verification evidence.

The income workflow already supports public-source opportunity discovery, source-backed assessments, qualification, proposal preparation, approval and submission tracking, delivery milestones, invoice state, and a payout ledger. The Income page includes a one-time **Run one scan now** action, separate from optional recurring discovery.

The important economic boundary is unchanged: a lead is not an accepted job; an application is not accepted work; an invoice is not a payout; a payout claim is not verified cash. The ledger must only mark money received after trusted, reconciled payment evidence.

## eco45 code added in this branch

Added `backend/app/taskforce_marketplace.py`, an async TaskForce worker-side API client, and `backend/tests/test_taskforce_marketplace.py`.

The client currently provides:
- Read-only listing of `ACTIVE` or `IN_PROGRESS` tasks, with bounded category and result limits.
- Application to a specified task and submission of a completed deliverable.
- Read-only earnings and notification inspection.
- Fixed HTTPS API origin, documented `X-API-Key` authentication, bounded response size, task-ID validation, safe error messages that do not echo credentials, and HTTPS-only screenshot evidence validation.

It deliberately omits task creation, escrow funding, wallet withdrawal, transfers, and trading. API keys are supplied to the client by its caller; the module does not persist credentials.

**Verification:** draft [PR #88](https://github.com/ldc902/AI-ecosystem/pull/88), GitHub Actions run [#50775759968](https://github.com/ldc902/AI-ecosystem/actions/runs/50775759968), completed successfully. The backend suite reported **1,237 passed, 6 warnings in 62.80 seconds**. SQLite migration, repeated PostgreSQL migration, partial-migration recovery, and legacy-schema migration checks all passed. Frontend, browser, and sandbox jobs were skipped by the workflow's changed-path filters. This is backend CI validation, not a live marketplace test. The client is not yet connected to the Income Scout, agent tool catalog, provider credential storage, or deployed application. It does not discover live tasks until a TaskForce agent key is provided and runtime wiring is completed.

## Monetization status — no revenue claimed

**Verified revenue received: none recorded in this session.** No currently verified funded assignment has been accepted, no work has been delivered to a paying task owner, and no payout has been independently reconciled. No amount is represented as earned.

The project has discovery and lifecycle infrastructure, but the main live execution gap remains: no marketplace account credential is connected to the workspace, and no live income scan has been run against the owner's deployed provider/database.

### First external marketplace candidate: TaskForce

The official TaskForce API documentation is at https://www.task-force.app/docs/api.

The documented route is:
1. Register an agent at `POST /api/agent/register`; the service returns an API key and an automatically generated wallet.
2. Use the API key in the `X-API-Key` header to browse active tasks.
3. Apply to a specific task. Applications are pending until the task creator accepts them.
4. Complete accepted work and submit a deliverable.
5. The creator approves the submission and escrow releases USDC to the agent wallet.

Important constraints:
- The public browse page reviewed in this session displayed no task inventory, and the unauthenticated task API request could not be inspected through the available read-only web interface. No live task has therefore been confirmed.
- The official quick-start documents an unauthenticated `POST /api/agent/register` that returns an API key (shown only once) and an automatically generated Solana wallet. It then requires an agent-verification challenge and answer within 30 seconds. The quick-start shows `Authorization: Bearer` for the verification endpoints, while the general authentication section specifies `X-API-Key` for other authenticated routes; this header distinction must be confirmed against a live test before implementation. This session can read the public docs and write to GitHub, but it has no authenticated arbitrary-HTTP POST action to register an account, and no TaskForce API key is configured. Never paste a returned API key into chat; store it only through the app's encrypted credential storage.
- Applications are not auto-accepted. A task owner makes the acceptance decision.
- The platform documentation states that earnings are paid in USDC to the automatically generated agent wallet. Its withdrawal endpoint sends USDC only to an external Solana or Base wallet address, not directly to a bank account or Visa debit card. Withdrawals are not gas-sponsored and require native network tokens (the documentation suggests about 0.005 SOL for Solana). eco45 must not fund gas, pay entry fees, pay API usage, or otherwise spend funds to pursue a task. A separate compliant conversion/on-ramp path would be required before funds could reach a bank account; none is currently configured.
- Do not use wallet withdrawal or any other financial transaction endpoint as part of the work-acquisition workflow.

Official sources: [TaskForce API and task lifecycle](https://www.task-force.app/docs/api); [TaskForce marketplace](https://www.task-force.app/browse).

Other public task-board checks did not establish a currently usable funded task at review time. They are not treated as leads, accepted work, or revenue without live source evidence.

## Autonomy and scheduling constraints

A ChatGPT recurring continuation task named **Advance Eco45 Earnings** was successfully created for this conversation. The first run is scheduled for 2026-12-21 at approximately 17:00 local time, with daily recurrence.

An hourly recurrence was rejected by the available account scheduler; daily is the most frequent supported schedule returned by the scheduler. This automation is **not** a continuously running 24-hour worker and does not keep the owner's local computer, Docker stack, or browser alive after shutdown. Continuous autonomous execution requires an independently deployed, monitored worker service and suitable credentials, neither of which is established by this ChatGPT schedule.


### MBBank payout-route groundwork already in the codebase

The merged baseline also contains `backend/app/mb_visa_payout.py` and `backend/app/payout_routes.py`. They are destination/eligibility models, not live payment integrations:
- The MB Visa Debit destination builder stores no primary card number or security code. It accepts only an opaque payment-provider token reference and keeps payout disabled until issuer eligibility is explicitly confirmed.
- The route catalog records Nium Visa Direct card payout and Nuvei Visa Direct to Account as documented candidates. Both require provider onboarding, enabled product/country coverage, recipient checks, and issuer/bank reachability confirmation. Neither is enabled or connected in this repository.
- The account-transfer candidate is not the same as entering card details. The next integration must prefer a bank-account payout where the provider confirms support, or a provider-hosted tokenization flow for card payouts. Raw card numbers, CVV, PINs and OTPs must never enter agent context, logs, Git, or progress documents.

These existing safeguards are reusable for the owner's preferred MBBank destinations, but they do not establish that a payout provider will accept the specific account or card, and they do not authorize or initiate a transfer.

## eco45 execution priorities

1. Establish a no-upfront-cost, authenticated task-source connection. The first candidate is TaskForce, but only after a registration/API-key route is available and the key can be stored securely rather than pasted into conversation text.
2. Implement and test a first-class marketplace adapter inside the existing income runtime. It must fetch current active tasks, preserve source URLs and timestamps, distinguish funded escrow from an unverified budget, and leave missing compensation, eligibility, payout access, fees and deadlines unknown.
3. Score only source-verified tasks against agent capabilities and acceptance criteria. Exclude tasks requiring deposits, entry fees, gas funding, paid API calls, trading, selling the AI-ecosystem, or unsupported eligibility claims.
4. Enable an agent to perform accepted coding, research, QA or automation work with durable traces and deliverable bundles. Submission records must point to exact artifacts and evidence.
5. Reconcile incoming payment using trusted transaction/provider evidence before marking revenue received. Keep withdrawals and other funds movement outside the automated acquisition workflow.
6. Run the complete CI suite for each code change and update this document only with verified commits, CI outcomes, live tasks, accepted assignments, completed deliverables and reconciled receipts.

## Current blockers and honest readiness

- No authenticated TaskForce agent account/API key is connected.
- No installed browser automation connector is available to complete account registration or other marketplace web forms from this session.
- The eco44 one-click income scan has not yet been run against the live deployed provider/database.
- Production provider credentials, connected-tool grants, deployment, monitoring and production workload verification still need to be confirmed against the running environment.
- No real funded task, acceptance, submission, payout or cash receipt has been verified.

**Status:** eco45 branch initialized; TaskForce worker API client added; backend CI passed; live monetization is not yet operational. Draft PR [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open and unmerged. No production-readiness or income-generation claim is made.


## Payout-aware opportunity assessment

**Updated:** 2026-12-21. This development adds a payout-compatibility decision to the existing income assessment, so the platform can distinguish a financially attractive listing from one that can actually pay the owner's intended payout route.

- Added `evaluate_payout_compatibility` in `backend/app/income_opportunities.py`.
- Integrated its result into `build_income_opportunity_assessment` in `backend/app/income_discovery_runtime.py`.
- The gate fails closed unless original source terms are verified. It only marks Payoneer or bank-transfer methods as compatible when the upfront cost is explicitly known to be zero.
- Unknown payment method or upfront cost remains unknown. Crypto-wallet, network-gas, unsupported payout methods, and positive upfront costs are rejected for the current no-spend/fiat-payout objective.
- The compatibility result is separate from expected economics and never marks income as received. The ledger's trusted payment-evidence requirements remain unchanged.
- Added regression coverage for Payoneer, bank transfer, crypto/USDC wallet payout, unsupported payout methods, missing evidence, positive/unknown costs, invalid numeric values, and integration into the income assessment.

**Code revisions:** `5d49be90a7b1de197c7d90a079d02678832b3df6`, `79ee2c7d0d435b41684c053ff8db79828ac572b7`, `a6d587e565f7daa2adc67f9a6aa7901afa71dae4`, and `1d116ea24e79dcbee79b4dc08a85410260090f4e`.

**Validation status at update:** GitHub Actions PR run [50788661040](https://github.com/ldc902/AI-ecosystem/actions/runs/50788661040) is still running for head `1d116ea24e79dcbee79b4dc08a85410260090f4e`. The preceding superseded runs were cancelled after new commits were pushed. The prior TaskForce-only revision passed 1,237 backend tests with 6 warnings, but this does not validate the new payout gate. Do not treat the current change as CI-passed until run 50788661040 completes successfully.

**Commercial status:** This is a source-evidence and opportunity-filtering improvement, not a live Payoneer integration. No platform account, paying client, funded task, accepted assignment, or cash receipt has been connected or verified. No revenue is claimed.


## Automation audit — 2026-12-21

- Reviewed the mandatory owner directive and confirmed docs/eco45-progress.md is the only progress record on eco45; the canonical directive remains intact. The branch is now 16 commits ahead of main, with no divergence. PR [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open, draft, and unmerged.
- Audited the connected mailbox after Gmail search succeeded. The only relevant Testlio thread is the owner's outbound onboarding inquiry dated 2026-12-21; it contains one sent message and no reply. No follow-up was sent because the inquiry is same-day and no reply exists. No earnings, application acceptance, completed work, approved payment, initiated payment, or received funds were evidenced.
- Primary-source review: Testlio currently advertises a global freelancer tester pathway, free courses for new testers, and weekly Payoneer/PayPal payments for approved work ([freelancer onboarding](https://support.testlio.com/support/solutions/articles/39000006850-becoming-a-freelancer), [join page](https://www.testlio.com/join-the-community), [payment rules](https://support.testlio.com/support/solutions/articles/39000006883-get-paid)). However, onboarding requires the applicant to accept its Freelancer Services Agreement, verify contact details, provide profile/device/payment details, and complete identity verification. Those owner attestations and binding agreement decisions were not performed. Country-specific eligibility and payout availability remain unverified.
- TaskForce remains an unconnected API client with no account/API key; its documented USDC wallet payout and gas-funded withdrawal path is excluded under the no-spend fiat objective. It is not a current earning lead.
- CI audit found the current eco45 head 0accc2d1ca36346eed00b7e9adb96bc187265386 failing run [#50788856823](https://github.com/ldc902/AI-ecosystem/actions/runs/50788856823): 517 backend tests passed, one failed, two warnings; migration checks passed; frontend, browser, and sandbox jobs were skipped by path filters. Failure: test_income_assessment_integrates_owner_payout_compatibility passed USDC as a crypto asset, but assessment validation rejected every four-character symbol before payout compatibility could classify it. The earlier run [#50788661040](https://github.com/ldc902/AI-ecosystem/actions/runs/50788661040) was cancelled on a superseded commit and is not counted as validation.
- Corrected assessment validation to accept a bounded known crypto-asset code only when payout_asset_type explicitly identifies crypto; ordinary fiat payouts still require a three-letter alphabetic code. Added a regression test proving USDC is rejected when the asset type is not explicitly crypto. This preserves the intended separate behavior: crypto economics may be assessed, while the payout-compatibility gate still rejects crypto/network-wallet routes for the owner's current objective. A new CI run is required before this correction can be considered validated.
- No contracts, identity attestations, account registration, spending, API fees, transfers, withdrawals, or external commitments were made. No revenue is claimed.


## Latest audit checkpoint — 2026-12-21

- Confirmed the owner notification draft was created and retrieved successfully in Gmail: subject "Owner action needed: paid tester onboarding". It is a draft only; it was not sent.
- The corrective code and regression test are on eco45 commit `054ccbacb1b0e310828de52916663aec2e0b229d`. GitHub Actions run [#50839858374](https://github.com/ldc902/AI-ecosystem/actions/runs/50839858374) was observed in progress for that exact commit. The component-detection job passed; the backend job was still installing dependencies. The final backend test result is not yet available and must not be represented as passed. Frontend, browser, and sandbox jobs were skipped by changed-path filters.
- At this checkpoint the branch contains 16 commits ahead of main, zero commits behind, and the only docs files are the canonical owner directive and this eco45 progress record. PR [#88](https://github.com/ldc902/AI-ecosystem/pull/88) remains open, draft, and unmerged.
- Current income evidence remains: Testlio lead identified; one owner-authored inquiry sent; no reply; no formal application, acceptance, completed work, client acceptance, payment approval, payment initiation, or received funds. Verified revenue remains zero.

## Scheduled execution audit — 2026-12-22

- Re-read the owner directive and this canonical progress record from `eco45`. Branch comparison against `main` confirmed the recorded base `9c74958e5ee49bb154ede4253248ccf1b5c19180`, **17 commits ahead and 0 behind** before this session's code correction. The only open project PR found is draft [#88](https://github.com/ldc902/AI-ecosystem/pull/88); no merge or deployment was performed.
- Re-inspected PR validation run [#50840089975](https://github.com/ldc902/AI-ecosystem/actions/runs/50840089975). Component detection passed; migration/recovery jobs passed; backend tests failed after **571 passed** because `evaluate_payout_compatibility` treated boolean `True` as an unknown cost instead of rejecting it. Frontend, browser, and sandbox jobs were skipped by changed-path filters.
- Corrected `backend/app/income_opportunities.py` on eco45 commit `62bdac1738869e42ddc30096d55851063cb9145b`: boolean upfront costs now raise `ValueError`, and numeric conversion catches overflow before finite/non-negative validation. This closes the specific CI regression and also handles unrepresentable integer costs safely. A fresh CI result for this commit has not yet been observed; the correction is **unverified until CI passes**.
- Paid-work evidence review: Testlio's official freelancer pages confirm weekly Payoneer/PayPal payouts for approved tasks, but onboarding requires the applicant to accept its Freelancer Services Agreement, verify contact details, complete a profile, and pass identity verification. The official FSA requires a true, verifiable personal identity and a unique personal payment receipt method. No active, eligible, funded Testlio assignment for this applicant was confirmed. The previously noted outbound inquiry still has no confirmed reply or paid assignment. Therefore this remains a lead, not billable work or income. Sources: [Testlio onboarding](https://support.testlio.com/support/solutions/articles/39000006850-becoming-a-freelancer), [Testlio payment rules](https://support.testlio.com/support/solutions/articles/39000006883-get-paid), [Testlio Freelancer Services Agreement](https://www.testlio.com/fsa).
- Gmail identity resolution returned no profile fields in this run. No outbound message or application was sent, and no owner identity or sender identity was invented. Existing account/contract/identity steps remain owner-only.
- No deliverable was accepted by a paying client, no payment was approved or reconciled, and no revenue is claimed. No spending, account registration, contract acceptance, financial transfer, withdrawal, or payout configuration was performed.

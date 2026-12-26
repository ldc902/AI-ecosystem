# AI Ecosystem — eco45 progress

**Updated:** 2026-12-26  
**Branch:** `eco45`  
**Base:** `main` (the branch was based on the current main head when this work was started).

## Mission

Build a commercially useful AI ecosystem in which every agent is general-purpose, independently capable, able to plan before acting, and able to produce real deliverables using tools and services actually connected to the workspace. Agents should retain session/workflow context, pass useful context through connected workflow links, and create bounded child agents when that materially helps. Independent and connected agents must coexist, with unsupervised and supervised modes remaining distinct.

Capability labels are routing hints rather than role limits. A missing connector, provider credential, runtime, or authorization must be reported precisely; plans or discovered APIs must not be represented as completed actions.

## Executable capabilities in the current eco45 implementation

### Create and edit images

The OpenAI Images integration supports still-image generation and now exposes `edit_workspace_image` as a first-class, task-scoped action.

- The agent finds an existing binary image with `list_workspace_assets` and supplies its exact asset ID.
- The edit adapter submits a PNG, JPEG, or WebP file to OpenAI's official image-edits endpoint using multipart upload.
- The returned image binary is validated and saved as a new shared workspace asset. The source image is never overwritten.
- The tool is available only for an explicit user edit request, an eligible configured OpenAI provider, and the existing per-agent native-operation grant.
- The request is audited before dispatch. When a request may have been accepted but cannot be confirmed, the action is recorded as `outcome_unknown` to prevent automatic billable retries.
- The existing image-generation budget also bounds edits. No schema migration or new provider credential is introduced; provider usage may be billable.

The initial implementation supports whole-image edits, not masks, inpainting, multiple-source composition, layers, or pixel-level local editing.

### Edit video clips and assemble multi-scene films

The branch supports short MP4 generation through the configured fal.ai integration. It also exposes `assemble_workspace_film` for editing a single saved clip or assembling multiple stored MP4 scene assets in the isolated FFmpeg worker. Each operation creates a new verified H.264 MP4 asset.

- One stored MP4 asset can be edited as a new derivative for trimming or subtitle rendering. Two to twelve assets can be assembled in final playback order.
- A single-clip edit retains the clip's original audio unless a replacement soundtrack is explicitly supplied.
- For multi-scene assembly, `preserve_source_audio=true` opts into trimming and concatenating each source clip's audio in timeline order; clips without audio contribute silence. A supplied soundtrack mixes underneath the original scene sound at a lower level when preservation is enabled, or replaces it when preservation is disabled.
- Optional per-scene `scene_ranges` provide source-footage in/out points in seconds, in final timeline order. Each range is validated against the probed source duration before rendering.
- Direct tasks such as “add subtitles to this video” and “caption this clip” are routed into tool-backed media execution. Explanatory questions about subtitles remain text-only.
- Selected footage is normalized to supported frame rates and 720p/1080p dimensions, then joined with hard cuts.
- Optional `subtitles` supply up to 200 timed cue entries on the final, post-trim film timeline. The isolated worker validates the SRT structure, cue ordering, markup characters, and cue end times before burning captions into the MP4 with FFmpeg/libass.
- Subtitle text and the completed MP4 are bounded in size. The resulting MP4 is probed and stored as a new shared Asset; source clips and soundtrack remain unchanged.
- The worker verifies the encoded output audio stream. In source-audio mode it time-aligns the source audio to each trimmed clip, inserts silence for clips without an audio track, and optionally mixes a lower-level soundtrack underneath with a peak limiter. Source assets are never modified.
- The worker has no network access and applies bounded file sizes, duration, execution time, and an unprivileged FFmpeg process.
- Assembly is distinct from short text-to-video generation.

The isolated editor supports a practical single-clip edit (trim and/or burn captions) while retaining source audio, plus multi-scene hard-cut assembly with optional source-audio preservation and soundtrack mixing. It is not yet a complete nonlinear editor: transitions, animated titles, graphic overlays, compositing, colour grading, and advanced sound mixing remain unavailable.

### Safe interaction with public page controls

The isolated Chromium browser now supports a bounded `click_button{text}` action for public-page controls such as expanding a disclosure panel or revealing a tab section.

- The action locates exactly one visible button by its accessible name.
- It only activates a native HTML `<button type="button">` that is enabled and outside every form. Implicit submit buttons, explicit submit buttons, form-contained buttons, hidden buttons, and arbitrary DOM elements are rejected.
- The existing browser request guard continues to allow only GET/HEAD requests; non-GET requests are blocked, and no authenticated session, cookies, downloads, uploads, private-network destinations, or scripts are available.
- The action is available only as one step in an explicitly requested public-page inspection and is returned in the browser action history.

This advances public web interaction; it is not a general desktop-control runtime and does not permit account changes, purchases, posting, or message sending.

## Existing foundations confirmed in eco45

- **Universal agent:** shared execution principles cover analysis, feasibility evaluation, planning, strategy, tool discovery, action, verification, broad task scope, and precise blocker reporting.
- **Planning and tool routing:** tasks are mapped against live tool schemas and operation permissions rather than being restricted by specialty labels.
- **Workspace inventory routing:** direct requests to list or inspect workspace products, projects, files, assets, repositories, agents, integrations, and similar resources enter the tool-backed read loop; ordinary idea lists and explanatory questions remain text-only.
- **Memory and workflows:** agent/session memory, workflow memory, resumable execution, checkpoints, connected workflow handoffs, and bounded child-agent creation exist in the backend.
- **Software and products:** agents have private/shared repository operations, workspace product files, sandboxed build/check operations, Git and GitHub delivery paths.
- **External tools:** native provider services, MCP discovery/connection, OpenAPI discovery/connection, and per-agent grants contribute to the live tool inventory.
- **Media:** OpenAI still images/GIFs, fal.ai short MP4 generation, image editing, and local multi-clip assembly are separate executable paths.
- **Commercial foundations:** opportunity discovery, business-model analysis, product validation, prospect/channel tracking, income ledger, and payment-event reconciliation are present.
- **Communications and browser:** email and public-browser integrations exist. Their actual availability depends on credentials, grants, task intent and runtime configuration; browser access is not unrestricted desktop control.

## Universal external-resource task routing — 2026-12-26

The shared task router now recognizes direct read requests against external development resources and sends them through the tool-capable execution loop instead of falling back to ordinary text completion.

Covered requests include repository and commit history inspection, branches, tags, pull requests, issues, releases, workflow runs, repository trees and files. The rule supports direct instructions and common “can/could/would/will you” variants. Explanatory requests and ordinary generated lists remain text-only, so a request such as “List three reasons why testing matters” does not trigger an external tool call.

This closes a concrete dispatch gap found by the eco45 backend CI regression: “List recent commits from the public GitHub repository acme/widget” previously completed through the text-only path without exposing or invoking the GitHub repository operation. The change is in the shared universal-agent router, not a GitHub-only agent profile, and does not add tools, credentials, permissions, or write authority. Existing live tool inventory, task-intent, and per-agent authorization checks remain authoritative.

Coverage added in backend/tests/test_universal_agent.py checks direct repository reads, model-planning routing, and negative cases for ordinary/explanatory lists. The existing orchestrator regression test_github_page_limit_accepts_100_from_provider_but_clamps_execution_to_50 exercises the end-to-end route and verifies the execution limit remains clamped.

**Validation status:** GitHub Actions was started for the updated eco45 head; final backend test results are recorded after that run completes.

## Remaining capability work

1. **Full video editing:** add transitions, animated titles, graphic overlays, compositing, colour grading, multi-scene source-audio mixing, and richer audio mixing.
2. **Image-editing depth:** add masks/inpainting, multiple source images, and revision history after provider input validation and runtime tests support them.
3. **Computer use:** implement and validate sandboxed computer interaction beyond public-page browser operations; do not imply unrestricted host desktop access.
4. **Build-anything loop:** strengthen the full product lifecycle: inspect source, implement, test, repair, package, version, deploy when authorized, and verify the deployed result.
5. **Operational readiness:** run provider preflights, supervised review/revision, multi-agent handoffs, long-run recovery and budget checks, production security, backup and restore validation.
6. **Revenue evidence:** prove a product or service can be delivered to a real buyer and independently verify payment receipt. Forecasts, offers, invoices, or API acceptance alone are not revenue proof.

## Validation added for image editing

- OpenAI media tests cover multipart endpoint selection, request data, safe filenames, response parsing, rejected source types/formats, and file-size limits.
- Native service tests verify image-edit registration and operation permission.
- Orchestrator tests check explicit user intent, negation blocking, audited dispatch, derivative asset creation, and preservation of the original image.
- Universal-agent tests confirm that editing an existing saved image is included in the shared agent contract.

Run the focused backend suite from `backend/`:

```bash
pytest tests/test_media_editing.py tests/test_openai_media.py tests/test_universal_agent.py tests/test_native_services.py tests/test_integration_permissions.py tests/test_orchestrator.py
```

The provider request is mocked in tests. These tests do not make a paid OpenAI request or prove that a production OpenAI credential is enabled. The isolated media editor has focused tests in `tests/test_media_editing.py` for one-clip jobs, multi-scene source-audio policy, audio/silence segment construction, soundtrack mixing, source-range validation, subtitle/SRT normalization, timeline limits, worker job validation, and generated FFmpeg trim/subtitle filters. The dedicated media-container CI smoke test builds the actual FFmpeg image, runs the queue worker and its unprivileged execution process for a single-clip captioned edit with preserved audio and a two-scene film with source-audio concatenation plus a lower-level soundtrack mix. It probes H.264/AAC output and verifies that source scene files remain unchanged. Browser tests cover the standalone-button DOM safety gate and reject submit/form-contained buttons.

The latest GitHub Actions push run for commit `bf2b948` completed with 1,015 backend tests passing and one failure in `test_tool_execution_failure_is_marked_partial_and_handed_to_downstream_agent`. The media worker smoke test passed both the one-clip caption/audio edit and the two-scene source-audio concatenation with a lower-level background soundtrack; the H.264/AAC streams were probed and source scene hashes remained unchanged. The isolated public-browser and sandbox smoke tests also passed. The frontend job was skipped by push path filtering. The only backend failure is the recurring downstream handoff test after an upstream tool-mode failure; the new media/audio tests passed. CI is not currently green. [View GitHub Actions run](https://github.com/ldc902/AI-ecosystem/actions/runs/51953259221).

## Documentation housekeeping

The `eco45` branch had no `docs/` directory when reviewed. The current main-branch owner directive has therefore been restored verbatim at `docs/direct-instructions-from-the-owner.md`. There were no older branch-local progress records to delete. This file is the single maintained `eco45` status record.

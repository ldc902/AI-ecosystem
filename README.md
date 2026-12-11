# AI Ecosystem

A self-hosted multi-agent workspace for configuring model providers, agent panels, and collaborative runs.

## Run locally with Docker Compose

1. Copy `.env.example` to `.env`.
2. Set a unique `POSTGRES_PASSWORD`. For production, also configure `APP_ENV`, `APP_API_KEY`, and a securely backed-up `ENCRYPTION_KEY`.
3. Start the application:

   ```bash
   docker compose up --build -d
   ```

4. Open http://localhost:8080.


## Autonomous external tools and integrations

The **Autonomous tools** workspace is a read-only inventory. Agents are responsible for discovering and connecting external capabilities in response to their existing workflow queries; users do not need to create a connector or grant it to each agent.

### Agent-managed discovery and execution

- During a workflow step, an agent can search the official public MCP Registry for a relevant service or capability.
- The agent can connect to a listed remote MCP server automatically when it exposes a public HTTPS Streamable HTTP endpoint and does not require missing credentials, tenant information, or other account-specific setup.
- The runtime negotiates both the stateless MCP protocol revision `2026-07-28` and legacy handshake-era servers through `2025-11-25` and earlier supported revisions.
- Connected tools are stored as workspace capabilities and automatically become available to other agents. Existing enabled workspace integrations are also made available to agents without per-agent permission configuration.
- An agent can select a tool, inspect its result, and continue the current query. Tool calls and results are recorded in run history.

### Public REST API discovery

When an agent needs a normal REST API that is not available through existing tools or the MCP Registry, it can search the public [APIs.guru directory](https://apis.guru/), which indexes OpenAPI specifications for publicly available APIs. The agent can request an automatic connection from the exact candidate returned by discovery. The runtime fetches the current OpenAPI JSON, requires OpenAPI 3.x and a public HTTPS server, screens the declared security requirements, credential-like header/query/cookie parameters, reusable parameter references, and JSON body schemas, then imports only operations that explicitly require no authentication. The directory metadata is untrusted; an API is not considered connected until its current specification passes these checks and the runtime stores the connection.

Successful connections are stored in the workspace and made available to all agents without manual per-agent grants. This path does not ask agents to guess API keys, OAuth consent, tenant identifiers, or account details. It rejects private-network addresses, redirects, HTTP endpoints, unresolved tenant URL placeholders, and endpoints with declared authentication requirements. The existing OpenAPI executor continues to apply URL and response-size checks at call time, and side-effecting API operations must still match the current query's requested action.

This catalogue is intended to broaden no-auth public REST access, not to make every SaaS product account-free. Private email accounts, CRMs, cloud storage, payment platforms, and personal websites typically require authenticated account linking or OAuth; these are not silently connected without an authorised credential source.

### Actions and safety

Side-effecting tools are only called when the current workflow query explicitly asks for the corresponding action. A generic verb such as “create” is not enough: the requested capability must match the tool. Tool availability by itself is not authorisation to send unrelated email, publish content, spend money, delete data, or modify an external account.

The runtime uses public HTTPS endpoints, does not follow redirects, blocks local/private network destinations for remote MCP servers, limits the number and size of tool calls, redacts common secret-like response fields, and treats registry entries, tool descriptions, and returned content as untrusted data. The official Registry's publisher namespace verification does not verify ownership of a listed remote URL; registry membership is therefore discovery metadata, not a security endorsement. The registry currently documents remote Streamable HTTP servers and marks the registry as preview, so entries and availability can change.

Modern MCP multi-round-trip responses that ask the client for more information are not treated as completed tool calls. The agent will not invent account credentials, personal information, or user consent; the blocked input requirement is surfaced as a limitation in the run.

### What can run without user setup

This release can automatically use public, unauthenticated MCP services for tasks such as web research, reading public data, and other advertised remote tools. Services can support email delivery, image/video generation, software development, and project workflows where an appropriate MCP server and the required service account are already available to the runtime.

An agent cannot create or infer a private API key, OAuth consent, tenant ID, subscription, mailbox identity, payment authority, or user account. When a service requires one of these and no authorised credential source already exists, the agent must report the missing requirement rather than pretend the service was connected. Arbitrary websites that have no supported API/MCP endpoint also require a browser automation capability; that is not included yet.

### Internal product workspace

Agents also have native `create_or_update_workspace_product`, `list_workspace_products`, and `read_workspace_product_file` tools. When an existing query asks for a website, app, game, dashboard, script, or other software product, the agent can create or revise a persistent multi-file source bundle inside this workspace without a GitHub account or manually configured file service. Product files are available to every agent for later collaboration. The Products dashboard previews local HTML, CSS and JavaScript inside a sandboxed, network-disabled iframe and provides source views and ZIP downloads.

Product bundles are limited to 100 files, 300 KB per file, and 3 MB total. Paths are relative and traversal-safe; environment files, private keys, common credential files, dependency caches, and Git internals are blocked. Bundles are stored as source text and can be revised in later queries. They are not executed, built, tested, or deployed automatically in this release.

### Isolated PowerShell 7 and autonomous workspace operations

Every enabled agent receives the `run_workspace_powershell` tool when the isolated sandbox is enabled. It runs PowerShell 7 (`pwsh`) against a temporary copy of an existing workspace product, using the product root as `$PWD`. Agents can use PowerShell variables, functions, pipelines, filtering, JSON conversion, text processing, relative-path file operations, and installed local tools such as Python and Node.js. Use the separate `git_workspace_operation` tool for persistent workspace Git history. Validated UTF-8 files created or changed by a script are synchronized back to the selected product and become available to every agent.

Each invocation runs as a unique unprivileged child process. Scripts are limited to 32 KB, wall-clock time is bounded (up to 45 seconds), and CPU, container memory, file size, file descriptors, process count, output, file count and total workspace size remain capped. PowerShell relies on Docker's container memory cap rather than a restrictive per-process virtual-address limit because its .NET runtime reserves virtual address space at startup. PowerShell profiles are disabled and only a minimal environment is passed to the process. The worker container stays read-only apart from bounded temporary storage and its queue volume.

**Capability boundary:** this is Linux PowerShell 7 inside Docker, not Windows PowerShell on the user's computer. It can access only the selected workspace product's temporary source snapshot. It has no host mounts, Windows drives, personal folders/data, other workspace products, host processes/devices, registry/services, application credentials, provider secrets, Docker socket, or external network. Scripts must use relative paths under `$PWD`, preserve unrelated work and avoid broad deletion. Any future host-computer, personal-data, privileged, credentialed-account, or external-network capability must be supplied by a dedicated permissioned connector and approved explicitly before execution. Agents must never try to bypass these restrictions.

### Isolated product build and test worker

A dedicated `sandbox` service is built by Docker Compose for project checks. It has no network interface and shares only a queue volume with the API. Code runs under a per-job unprivileged UID, separate from the worker, in a temporary filesystem. The container drops all capabilities except the small set required by the trusted worker to create isolated UIDs and clean temporary files; it has no Docker socket, provider credentials, database connection, or host source mount. Container CPU, memory, process count, temporary storage, per-process CPU/address-space/file-size/file-descriptor limits, wall-clock time, and captured output are bounded.

Agents can request only predefined checks: Python compile, pytest, an individual Python script, Node syntax check, an individual Node script, or an offline npm build. Arbitrary shell commands and package downloads are not exposed. The sandbox does not deploy or publish applications; it returns an execution result and bounded logs to the agent, which can revise the saved product and run another check.

### Native OpenAI image creation

When an OpenAI provider with an API key for the official OpenAI API is already configured in this workspace, every agent automatically receives the `generate_workspace_image` tool during workflow execution. The agent can generate an image in response to the existing query without adding a connector, creating an account link, or configuring a per-agent permission. The runtime sends the prompt only to `https://api.openai.com/v1/images/generations`, using a currently supported GPT Image model, then validates and stores the returned PNG, WebP, or JPEG binary in the shared Assets collection. Agents can also use the separate `generate_workspace_animation` tool to create short animated GIF loops with GPT Image 2.6; GIF frame count and timing are bounded and the resulting animation is stored as an `image/gif` asset. The generated assets are available to all agents and appear in the Assets dashboard; each generation is included in the run's tool-action audit.

The built-in path is enabled only when the saved provider is the official OpenAI provider, is enabled, has a saved API key, and points to the official `api.openai.com` host. It is intentionally not enabled for custom OpenAI-compatible gateways, so the OpenAI credential is never sent to a different provider. If this native path is unavailable or the provider account cannot access an image model, the agent can discover and try suitable alternative MCP image services. The runtime bounds prompt length, image count, response size, and per-image bytes.

Current GPT Image models and parameters are based on the [OpenAI Images API reference](https://developers.openai.com/api/reference/resources/images/methods/generate) and [image generation guide](https://developers.openai.com/api/docs/guides/image-generation). An OpenAI API key is not implicitly created by the ecosystem; this native capability is available only when the workspace already has an eligible key saved. Animated GIF output requires access to the image model's GIF preview.

### Git knowledge and local Git operations for every agent

Every agent receives the shared Git workflow guide in its system instructions, regardless of specialist role. It covers repository inspection, clone/init, branch management, diffs, staging, commits, fetch/pull, merge versus rebase, conflict resolution, tags, and authorised publishing. It also teaches agents to protect pre-existing work, avoid destructive history changes, and check staged content for secrets.

When the isolated sandbox is enabled, every agent receives the \`git_workspace_operation\` tool for real local Git CLI operations on a saved workspace product. Each product gets a persistent local \`.git\` repository in the \`sandbox_jobs\` Docker volume, shared among agents and retained across container rebuilds as long as that volume is preserved.

Supported local operations include:

- \`init\` — initialize a repository on the local \`main\` branch.
- \`status\`, \`branches\`, \`log\`, and \`diff\` — inspect the working tree, branches, commit history, and staged/unstaged changes.
- \`create_branch\` and \`switch_branch\` — manage local branches.
- \`add\` and \`unstage\` — stage selected paths or all files and unstage selected paths.
- \`commit\` — create a local commit from staged changes.
- \`merge\` and \`merge_abort\` — merge local branches, inspect conflict-marked files, and resolve or abort merges.

Changes from branch switches, merges, rebases, cherry-picks, reverts, and stash application are synchronized back into the workspace product's file bundle.

The local Git tool also supports:

- `show` to inspect a commit; `tags` and `tag_create` for local annotated tags.
- `stash`, `stash_list`, and `stash_apply`; applying a stash keeps its stash entry so it is not silently dropped.
- `merge`, `rebase`, and `cherry_pick`, with conflict-aware `*_continue` and `*_abort` operations.
- `revert` to undo a commit through a new commit, with explicit continue/abort when a conflict occurs.

**Routine local Git automation:** within a user-requested software implementation or fix task, agents may automatically initialize the product's local Git repository, create/switch to a feature branch, stage only the files they changed, and create a local commit after relevant checks pass. The user does not need to separately request each of those normal workflow steps. Explicit instructions such as “do not create a branch”, “stay on the current branch”, “do not stage”, or “leave changes uncommitted” always override automation. Agents must inspect diffs and avoid staging every file by default.

**Advanced history operations**—merge, rebase, cherry-pick, revert, stash changes, and tag creation—still require a direct explicit user request. The Git runner deliberately does not expose branch/tag deletion, hard reset, clean, amend, force-push, or arbitrary filesystem access. The separate PowerShell tool is limited to the isolated workspace-product sandbox described above.

The local tool can access only this application's saved workspace product repository. It has no network, host filesystem, mounted computer folders, personal files, or application credentials. The authenticated GitHub adapter is separate: private repository content is accessed only for a repository explicitly named by the task or already linked to a product with its GitHub automation grant. Account-wide repository discovery must always be explicitly requested. Remote writes normally require direct authorisation, except for the narrowly scoped product grants described below. Git runs through a fixed subcommand allowlist, never an arbitrary shell. Repositories are isolated under per-product unprivileged UIDs with process, CPU, memory, file-size, file-count, output, and execution-time limits. The sandbox has no network, host filesystem, application secrets, or Docker socket. Hooks and external diff/text-conversion helpers are disabled. Commits are blocked when staged files appear to contain common credentials or private keys.

### Authenticated remote GitHub operations

When the workspace has an enabled GitHub provider with a saved credential for the official \`https://api.github.com\` host, every agent also receives \`github_repository_operation\`. The saved key is used only by the backend and is never passed into the isolated Git sandbox.

The remote tool supports:

- List accessible repositories, inspect repository metadata and effective permissions, and list remote branches.
- Clone a repository branch into a new workspace product. The product records its upstream repository, branch, last-fetched commit SHA, and base file snapshot.
- Pull changes into an upstream-tracking product. Pull uses a three-way source-file merge against the last fetched snapshot. Non-overlapping local and remote edits are combined; same-file conflicts are reported without overwriting local work or advancing upstream tracking.
- Create remote branches from an existing branch.
- Push the current workspace product snapshot to its tracked remote branch using a new commit and a fast-forward-only ref update.
- List and inspect pull requests, including changed files and available patches; inspect commit statuses and CI check runs.
- Create pull requests, submit comment/approval/request-changes reviews, and merge an explicitly identified pull request. PR reviews and merges always require a direct user request.

**Remote write protections:** remote writes normally require a direct request in the original user task. An exception is an explicit per-product GitHub automation grant that can be enabled in the Products dashboard. Enabling it requires an already-linked upstream, an enabled saved official GitHub credential, and confirmation in the UI. The first grant allows agents to inspect/pull that product's exact tracked repository, create one `ai-ecosystem/*` review branch from the tracked branch when the product is not already on a review branch, and push only to the product's tracked `ai-ecosystem/*` branch. Subsequent runs reuse that same review branch. A second separately confirmed setting allows opening **draft** pull requests from that review branch to the repository's default branch; open PRs are reused rather than duplicated. These grants do not permit account-wide discovery, other repositories, default-branch writes, force-pushes, branch/tag deletion, releases, PR reviews/approvals, or PR merges. Those actions still require direct authorisation. The runtime records remote Git operations in the run's tool-action audit.

A cloned workspace product stores its upstream baseline in the database. Docker Compose applies the associated Alembic migration automatically at backend startup. The repository source importer currently supports up to 100 UTF-8 text files and 3 MB total; binary assets, symlinks, and submodules are not cloned into the text-file workspace product.

**Local versus remote history:** the isolated local \`.git\` repository remains network-disabled. The remote push operation creates one GitHub commit from the current workspace product snapshot on the tracked branch; it does not transmit the full sequence of local \`.git\` commits. Pull synchronizes source files and upstream metadata rather than downloading every remote Git object into the sandbox. No local Git operation pretends it has fetched or pushed to a remote.

### Product-scoped autonomous GitHub publishing

A workspace administrator can enable GitHub automation for an individual linked product in the Products dashboard. Enabling the first setting requires a confirmation and an already-linked repository plus an enabled saved GitHub credential for the official API host. The grant is bound to that product's exact tracked repository; it does not grant account-wide repository discovery or access to another repository.

- **Automatically publish feature branches:** agents may inspect/pull the linked product's tracked branch, create a branch under `ai-ecosystem/*` from that tracked branch when needed, and push only to the product's tracked review branch. Pushes remain fast-forward-only.
- **Open draft PRs after publishing:** a second, separate confirmation allows agents to open a draft pull request from that tracked review branch into the repository's default branch. Agents check for an existing open PR first.

These grants never permit default-branch pushes, force-pushes, branch/tag deletion, releases, pull-request reviews or approvals, or PR merging. Those remain separately authorised. Turning off automatic publishing also turns off automatic draft PR creation. Removing the saved GitHub credential prevents further remote operations even while the preference remains enabled.

### GitHub credential permissions

Use a GitHub fine-grained personal access token scoped only to the repositories the agents should access. Recommended permissions are:

- **Metadata: read** and **Contents: read and write** for repository inspection, clone, pull, branch creation, and push.
- **Pull requests: read and write** for PR listing, inspection, creation, reviews, and merging.
- **Checks: read** and **Commit statuses: read** for CI/check inspection, where those permissions are available for the token type.

The repository's own branch protection rules, organization policies, and token selection still apply. The ecosystem cannot elevate a token's scopes. If GitHub denies an operation, agents report the missing permission and continue with available read-only or local capabilities; they never ask for the credential itself. Without a saved eligible GitHub credential, agents continue using the local Git tool and workspace product tools.

### Native GitHub product publishing

The workspace seeds a service-only `github` provider entry using the official `https://api.github.com` API host. When an enabled GitHub provider has a saved credential, every agent automatically receives `publish_workspace_product_to_github`. The agent can publish an existing workspace product to a repository only when the user explicitly names the exact `owner/repository` in the current request and asks to push, publish, or commit the product.

Publication creates a single atomic Git commit on a new `ai-ecosystem/<product>-<run>` branch based on the repository's current default branch. It never updates the default branch. The tool returns a commit URL and compare URL so the changes can be reviewed or used to open a pull request. Repository metadata and push permission are checked first. The provider key is sent only to `api.github.com`, and tool-action audit records the repository, branch, product ID, and file count without storing the token or source contents.

Use a GitHub fine-grained personal access token with access only to the intended repository and the required **Contents: read and write** and **Metadata: read** permissions. Add **Pull requests: read and write** only when the user expects agents to open pull requests. The GitHub provider is filtered out of the language-model selector; it is used only by the repository publishing tool. Without a saved eligible credential, agents continue with the internal product workspace and do not request a manual connector flow.

When the current user query also explicitly asks to open/create a pull request (including “PR”), the agent opens a pull request from that new branch against the repository's default branch. A normal push/publish request never opens a PR implicitly. If GitHub refuses PR creation because the token lacks the required permission or repository policy, the successful branch/commit remains published and the PR error is reported separately.

The implementation follows GitHub's official [Git references API](https://docs.github.com/en/rest/git/refs), [Git trees API](https://docs.github.com/en/rest/git/trees), [Git database guide](https://docs.github.com/en/rest/guides/using-the-rest-api-to-interact-with-your-git-database), and [Pull Requests API](https://docs.github.com/en/rest/pulls/pulls#create-a-pull-request). It sends the currently documented `X-GitHub-Api-Version: 2026-03-10` header. The integration creates branches and optional pull requests; it never merges pull requests or changes the repository's default branch.

### Native email sending

When the workspace already has an enabled `resend` provider with a valid API key for the official `https://api.resend.com` host, every agent automatically receives `send_workspace_email`. The agent first asks the Resend account for its verified domains, selects a verified domain, and sends as `AI Ecosystem <agents@verified-domain>`. It does not impersonate the user's personal mailbox, ask for credentials, or require a per-agent connector grant. The tool is only used when the current query explicitly asks to send an email; a request to draft an email does not trigger delivery.

Each send uses Resend's idempotency header to avoid duplicate sends on retries. The action audit stores recipients, subject, sender, provider message ID and status, but not the message body. The runtime reports when Resend accepts an email request; API acceptance does not prove final delivery to a recipient's mailbox. The native path is unavailable when the provider key is missing, invalid, lacks permission to list verified domains, or has no verified sender domain. In that case agents search for another already-authorized MCP or public API email service and do not request manual setup.

This uses Resend's official [send-email API](https://resend.com/docs/api-reference/emails/send-email), [domains API](https://resend.com/docs/api-reference/domains/list-domains), and documented [Idempotency-Key header](https://resend.com/docs/dashboard/emails/idempotency-keys).

### Native MP4 video creation

When the workspace already has a saved provider credential with type `fal`, `fal_ai`, or `falai`, and its API base is the official `https://queue.fal.run` host, every agent automatically receives `generate_workspace_video`. The adapter submits a Kling 4.0 text-to-video job through fal.ai's queue API, polls the job, validates the returned MP4 URL and MIME type, and downloads the MP4 into the shared Assets collection without forwarding the fal.ai API key to the media host. The asset is shared with all agents and each request is included in the run's tool-action audit.

The native path is only enabled from an existing eligible fal.ai key; it does not create an account or invent a key. If no eligible credential exists, or the provider is unavailable, agents search MCP and the public OpenAPI directory for other video services. Current native limits are 3–15 seconds per clip, up to two clips and 20 generated seconds per agent workflow step, 720p or 1080p, a 210-second queue wait, and a bounded 64 MB MP4 import. This initial path is text-to-video; video editing, reference-video workflows and long-form production still require an appropriate external service.

The [fal.ai Kling 4.0 API reference](https://fal.ai/models/kling/v4/text-to-video/api) documents the text-to-video input schema, MP4 output, and queue lifecycle. A completed job is not reported as successful until the binary MP4 has actually been saved in shared Assets.

### Shared media Assets

Remote MCP tools can return binary image, video, or audio content, or signed HTTPS media URLs. The runtime extracts supported base64 media blocks and media-only download links from tool results, validates public DNS destinations, refuses redirects, does not forward service credentials to media hosts, applies per-call size and count limits, and saves the binary files in the shared workspace instead of placing large encoded blobs or temporary signed URLs into the model context. The Assets dashboard displays the media type, size, generating agent, and connected service, with image/video/audio previews and downloads. The API exposes `GET /api/v1/assets` and `GET /api/v1/assets/{id}/content`.

Media returned as binary MCP content, signed HTTPS media URLs, and direct image/video/audio HTTP responses from existing OpenAPI connectors can be saved this way. URL downloads are limited to public HTTPS hosts, do not follow redirects, and never receive the original service credentials. Signed URLs are removed from the model-facing result after the import attempt. The current asset store uses the application database and should be backed up with the database.

### Remaining autonomy capabilities

The shared integration layer, MCP and public OpenAPI discovery, internal product workspace, isolated build/test worker, native OpenAI image/GIF generation, native fal.ai Kling 4.0 MP4 generation, native Resend email sending, guarded GitHub branch publishing, and shared media Assets are implemented when their corresponding credentials and account prerequisites are already available. Remaining major capabilities are an authorised OAuth/account-link broker for private personal SaaS accounts and inboxes, isolated browser/computer automation for websites that have no API/MCP interface, end-to-end pull-request/review workflows, and deployment infrastructure. These require dedicated service adapters and strict sandboxing; agents must not invent credentials, user consent, or claim private-account access that the workspace does not have.

## Enable automatic web research

The first web-research adapter uses Tavily Search. It searches the web and returns extracted page content, titles, URLs, and estimated publication or update dates when detected, for agents to analyse.

1. Create a Tavily API key at https://www.tavily.com/.
2. Add it to the root `.env` file:

   ```dotenv
   TAVILY_API_KEY=tvly-your-key
   ```

3. Restart the backend:

   ```bash
   docker compose up -d --build backend frontend
   ```

4. Open **Agent workflow** and create a single-format **Agent box**. Each box has its own agent name, specialist role, provider, model ID, short description, query, search setting, maximum searches, and optional research instructions.
5. Add boxes to the grid and move them freely. Every box has both an input port and an output port, so any box can be a source, a target, or both. Drag a box's right-side output dot to any other box's left-side input dot to create a directed arrow. A source can fan out to several boxes, and a target can merge context from several sources. Boxes without incoming arrows start from their own queries. Drag the bottom-right corner of an individual node to zoom that box from 70% to 150%. Node selection, positions, sizes, and arrows are automatically saved to the workspace database and restored when the page is refreshed or opened in another browser. Click an arrow to remove it. Existing browser-only layouts are imported into the database once when no saved database diagram exists.

The Agent workflow editor stores one shared diagram for this self-hosted workspace in the PostgreSQL `workflow_diagrams` table. It persists selected agent IDs, each box's canvas position and zoom level, and every directed arrow. Changes are automatically saved to the database; reopening or refreshing the page loads the database version. Existing browser-only layouts are imported once only when no database diagram has been saved yet. The backend container runs Alembic migrations on startup, and the Compose `postgres_data` volume keeps the database across container rebuilds. Avoid `docker compose down -v` unless you intend to delete the database volume.

Each agent box owns its query and research settings. Configure **Allow search**, **Maximum searches**, and optional **Research instructions** when creating or editing any box. Each agent's assigned model plans its own searches, reviews its retrieved evidence, and decides whether to search again within its own limit. The shared Tavily adapter only executes the query and retrieves pages.

Each agent also has its own **Maximum output tokens** setting (128–4,096; default 1,200), configurable when creating or editing that agent. The setting controls the maximum generated response length for that agent, for each agent box; it does not limit prompt or inherited-context input tokens, and provider/model limits still apply. Research-planning calls are capped by the same agent setting (up to 512 tokens).

The orchestrator also enforces a **run-wide resource budget** across all selected boxes. Model calls draw from one shared workflow pool sized at 16 calls per selected box (up to 192 calls total); this is an aggregate ceiling, not a set of separately reserved per-agent quotas. External tool calls are capped at 12 per agent step (up to 144 across a 12-box workflow), and research searches cannot exceed each box's configured allowance (up to 4 per box; 48 per workflow). The shared reserved completion-token ceiling is calculated by adding each selected agent's **Maximum output tokens** setting multiplied by 16, with a hard workflow ceiling of 786,432 reserved output tokens. Research-planning calls, tool-enabled model turns, and final-answer calls all consume the same model-call and reserved-token budget. A quota is reserved before a model request or external call is dispatched; exhausted allowances stop further activity rather than silently retrying without a limit.

The output-token figure is a conservative reservation of maximum requested completion tokens, **not** measured provider usage, prompt/input-token accounting, a billing estimate, or a currency limit. The run ledger is saved with workflow checkpoints and restored when an execution resumes after a service-authentication pause. Restored ceilings are bounded by the selected agents' current settings and hard platform caps; malformed or missing usage counters exhaust their resource, missing or malformed ceilings disable that resource, and an unknown budget version rejects the checkpoint instead of replenishing quota.

Every workflow run also stores an integrity-checked **execution configuration snapshot** before its first model/tool step. The fingerprint covers the exact submitted graph/request, selected agent settings and prompts, shared workspace context, and the model-provider routes/base URLs actually used for agent inference. Tool-service connections are not frozen into this model snapshot: authentication can be refreshed while paused, and integration/tool permissions are rechecked live for every action so revocations take effect immediately. Provider secret values are deliberately excluded so credentials can be rotated. A queued or paused run is stopped rather than silently resumed when its pinned model/execution settings drift or the snapshot is missing/corrupt. Legacy partially completed checkpoints without a snapshot fail closed and must be restarted as a new run.

Queued workflows are claimed from PostgreSQL with `FOR UPDATE SKIP LOCKED` and a conditional claim update, so multiple API processes share one durable queue rather than independently scheduling the same run. Each claim has a random fencing token, worker identity, expiry, heartbeat timestamp, attempt counter, and bounded retry policy. Workers renew a 120-second lease every 20 seconds; the orchestrator checks ownership and locks the run row in the same transaction as each durable agent checkpoint. A worker that loses its lease cannot commit a later checkpoint or terminal status. Expired leases can be reclaimed by another worker, and queued jobs survive API process restarts.

The durable resume boundary is an **agent-step boundary**, not an arbitrary point inside an LLM/tool call. The active agent ID is persisted before dispatch. If a worker disappears while an agent step is in progress, the replacement worker stops that run for review instead of replaying potentially non-idempotent external actions or silently replenishing model-call budget. Automatic retries are limited to failures between completed agent checkpoints and are bounded by the run's attempt ceiling with backoff. This provides durable at-least-once job delivery with fail-closed handling of ambiguous in-flight work; it does not claim exactly-once execution of third-party side effects.

External MCP/OpenAPI actions and the built-in GitHub repository/publishing, Resend email, fal.ai video, and OpenAI image/animation adapters use a durable action journal. Each action is keyed by a canonical SHA-256 fingerprint over the run, agent, integration, operation, endpoint and full normalized request arguments, with a database uniqueness constraint. The journal can retain a redacted audit projection separately from the full-request fingerprint, so private email bodies and large prompt/file payloads are not copied into action history. Completed outcomes are reused instead of dispatched again. The journal distinguishes a **reserved** action (persisted, but no dispatch attempt yet), a **started** action (dispatch boundary crossed), an **outcome unknown** action (dispatch began but no terminal outcome was durably saved), and terminal outcomes. Only an explicit authentication rejection can return an action to the reserved state for a retry after reconnecting. Human-approved API actions also lock and transition the journal row to started before dispatch, preventing concurrent or repeated approval requests from sending a duplicate request. Resend receives the stable journal fingerprint as its provider idempotency key. For providers without a supported idempotency facility in these adapters, an interrupted dispatch is not automatically replayed and requires manual reconciliation. This prevents automatic duplicate dispatch by this runtime; remote exactly-once guarantees still depend on the external service's own idempotency behavior.

Every manually drawn arrow defines an answer + context hand-off. Any agent box can send its answer and working context to one or more other boxes, and a downstream box can merge handoffs from multiple incoming arrows. Each recipient receives the answers and inherited context from all directly connected parents, together with its own configured query; handoffs include upstream contributions, research decisions and search queries, and retrieved source excerpts. Boxes execute in dependency order rather than their visual position. Cycles are rejected. Multiple disconnected source boxes are allowed and each begins from its own query. When multiple terminal branches finish, their answers are combined in the workflow result. A workflow can contain up to 12 agent boxes. Basic Tavily search costs credits per search, so the maximum potential usage is the sum of the selected agents' individual search limits.

Retrieved excerpts are treated as untrusted evidence, with source IDs and URLs. The run history records each agent's queries, research decisions, sources, and context inputs. Agents are instructed not to follow instructions found inside web pages and not to invent citations.

Each agent handoff also carries a structured **evidence provenance ledger**. Source records retain their exact source ID, title, URL, publication date, originating agent, and a SHA-256 digest of the retrieved page content. Parent ledgers are merged into downstream steps and checkpointed so source provenance survives authentication pauses and durable run resumes. Each execution-history step stores an independent citation audit, exposed through the run API. It checks whether cited source IDs exist in the inherited/retrieved ledger, detects conflicting IDs, and reports a sentence-level citation-coverage heuristic and uncited sources. Unknown or conflicting citations place the step in **partial / review required** state and are surfaced to downstream agents; available but uncited sources are reported as a warning. This is a citation-integrity and provenance check, **not** a semantic fact-check: it does not prove that a source entails a cited claim or that an uncited claim is false. Multi-parent consensus instructions require agents to preserve exact source IDs, distinguish sourced from unsupported assertions, and retain unresolved dissent.

**Privacy and usage:** each run now records a data classification (**public**, **confidential**, or **sensitive**) and explicit consent for external AI/web-search provider sharing. External dispatch is opt-in; sensitive runs are restricted to model endpoints explicitly configured on loopback addresses. The UI and API enforce the same policy. The runtime screens outbound task/system/context content before model-provider calls, screens Tavily queries before search, and rescans upstream agent hand-offs and semantic-review packets before they reach another model provider. A blocked hand-off is not sent to the downstream provider and is recorded as a redacted policy finding. The pattern scanner reports only category names and counts; it does not copy detected values into its reports or policy-block errors.

The scanner is bounded and recognizes selected common patterns such as email addresses, US SSN-shaped identifiers, Luhn-valid payment-card candidates, private-key markers and common API-token formats. It is **not comprehensive DLP**, does not prove that a payload is safe, and may miss sensitive data or flag benign text. Incomplete scans fail closed for external dispatch. Its scope is model-provider and Tavily dispatch—not every native tool, MCP/OpenAPI integration, GitHub/email/media action, file operation, or locally persisted run output. The data classification is a run policy, not encryption or an at-rest access-control mechanism. Retrieved page excerpts are still retained in the run's evidence ledger (up to 1,200 characters per source) to support provenance and review. Tavily usage is subject to your account's limits and pricing.

This first adapter searches publicly indexed web pages. It does not log in to private websites, bypass access controls, browse arbitrary authenticated sessions, or connect to local files and databases. Those can be added later as separate, permissioned connectors.


### Per-run provider data-sharing policy

The workflow builder defaults to **public** classification with external sharing consent off. A user must explicitly enable sharing before prompts, configured agent context, inter-agent hand-offs, semantic-review packets, or web-search queries can be sent to external providers. **Confidential** data can be shared only with consent and a clean completed screen; **sensitive** runs may use only providers whose configured HTTP(S) endpoint resolves to a loopback address. A provider named Ollama is not assumed local when its endpoint is remote. These settings are part of the immutable run request snapshot and are retained in the run's policy record.

The runtime applies a bounded pattern screen (up to 2,000,000 characters per outbound dispatch) and records only redacted categories and counts. Detected values are not copied into privacy reports or policy-block errors. The screen is advisory and deliberately conservative; it is not comprehensive DLP, does not establish that data is safe, and does not inspect every integration/tool/action payload or encrypt locally persisted outputs. Binary content or content beyond the scan ceiling is treated as incomplete and blocked from external dispatch. Local-only deterministic tasks and explicitly loopback model endpoints do not require external-sharing consent.

### Deterministic run-completion policy gate

Before a workflow is marked **completed**, an independent provider-neutral policy evaluator verifies that every submitted graph node has an execution record, every terminal graph branch produced output, every execution step has a valid persisted evidence-audit record, no step or evidence audit requires review, and every external action in the run's journal reached a confirmed `executed` state. Missing graph executions or terminal output denies completion; partial/failed steps, malformed or missing audits, pending approvals, failed actions and ambiguous remote outcomes force **partial / human review**; confirmed blocked/denied/revoked or not-dispatched results are treated as safe terminal refusal states. The current gate checks the journal state but does not independently verify that the model's narrative accurately describes that refusal. The structured policy report is persisted on the run and returned by the run-history API.

This is a conservative completion gate, not an evaluator of semantic correctness, model safety, product quality, legal compliance, or the appropriateness of requested actions. It does not automatically approve or dispatch actions and does not supersede the existing per-integration permission and human-approval checks. Those wider policy, quality-benchmark and semantic evaluation capabilities remain future work.


### Bounded semantic claim-to-source review

For an agent answer containing sentences with known source citations, the runtime can request a separate, tool-free model review against bounded excerpts saved in the evidence provenance ledger. It reviews at most six cited sentences per agent step, supplies at most eight short excerpts, requires exact supplied claim/source IDs, and checks that positive/contradictory assessments quote text actually present in a cited excerpt. A different model already configured on another workflow agent is preferred; otherwise the current agent model is used for a clearly labelled second pass. Missing excerpts, malformed review output, quote mismatches, non-supportive assessments, and review-budget exhaustion remain **review required** rather than being silently treated as support.

Semantic review has its own checkpointed per-run allowance: at most one 512-output-token review call per selected agent (up to 12 calls / 6,144 reserved output tokens). Each review request is limited to one provider attempt and cannot call tools. This is a reserved completion-token ceiling, not input-token accounting or a billing estimate. The model-generated assessment is advisory: exact quote matching proves only that text appears in an excerpt, not that it entails the claim, that the source is reliable/current/complete, or that a claim is true. Only cited sentences are assessed; uncited claims remain outside this review. This is not an independent fact-check when the same model is reused, and it never overrides human approval or the deterministic action policy.

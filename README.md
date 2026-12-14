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


## Troubleshooting Docker Compose startup

If Compose reports that `ai-ecosystem-backend-1` is unhealthy, collect the backend and database startup logs before deleting or recreating any volumes:

```powershell
docker compose ps -a
docker compose logs --tail=200 backend
docker compose logs --tail=100 db
```

The backend applies Alembic migrations before starting its HTTP server. Its health endpoint also checks PostgreSQL, so the backend is not ready until migrations have completed and a database query succeeds. The backend health check allows a 240-second startup grace period for a fresh database; this does not hide a persistent database or migration failure.

Check the root `.env` file against `.env.example`. In particular, `DATABASE_URL` must use the Compose service hostname `db` (not `localhost`), and its database, username, and password must match `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD`. Do not paste secrets into issue reports or chat.

After correcting the environment or a confirmed configuration issue, rebuild and restart only the application services:

```powershell
docker compose up -d --build backend frontend
docker compose ps
```

If the backend log shows an Alembic revision or SQL error, keep the existing `postgres_data` volume and provide the complete traceback. Do not run `docker compose down -v` as a troubleshooting shortcut; that deletes the database volume and its stored workspace data.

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

### Owner-authorized Google Workspace account linking

The Autonomous tools page can link one Google account for this self-hosted workspace through an owner-initiated OAuth authorization-code flow with PKCE. Configure a Google OAuth **Web application** client in Google Cloud, enable the Gmail API and Google Drive API, and set the following server variables to the values for that client:

```dotenv
GOOGLE_OAUTH_CLIENT_ID=your-web-client-id
GOOGLE_OAUTH_CLIENT_SECRET=your-web-client-secret
GOOGLE_OAUTH_REDIRECT_URI=https://your-workspace.example/api/v1/auth/google/callback
PUBLIC_APP_URL=https://your-workspace.example
```

Register the exact redirect URI in the Google OAuth client. The local-development example is `http://localhost:8080/api/v1/auth/google/callback`; production configuration requires HTTPS for both the callback and public app origin. Restart the backend after changing environment variables, then open **Autonomous tools → Google Workspace → Connect Google** and approve the consent screen.

The authorization asks only for identity (`openid email profile`), Gmail read-only (`https://www.googleapis.com/auth/gmail.readonly`), and Drive read-only (`https://www.googleapis.com/auth/drive.readonly`). It does not request Gmail send/modify, Drive write, file sharing, or broad account access. The backend validates OAuth state and PKCE, verifies the Google account email, checks that both data scopes were granted, and stores the refresh-token document encrypted with the workspace `ENCRYPTION_KEY`. The token is never returned by the status API or passed to an agent/model.

After linking, agents in a workflow can receive the `google_workspace_operation` tool. It is not automatically called and private account content is not injected into prompts: the agent must use it only when the current user task explicitly requires the linked Gmail or Drive data. Supported operations are `search_gmail`, `read_gmail_message`, `search_drive`, and `read_drive_file`. Gmail message bodies and readable text files may be returned to the agent's configured model provider as part of that explicit request; treat that as sharing the selected content with the provider. Tool actions are recorded in run history/audit. Email attachments and binary Drive files are not downloaded. Google document formats other than Docs remain metadata-only in this initial adapter.

If Google revokes or expires the offline grant, the same workflow pauses with a **Reconnect Google Workspace** notification. Reconnecting resolves the notification and resumes the saved run; it does not silently substitute another account. **Disconnect** removes the locally stored credential and attempts to revoke the Google refresh token; the UI reports whether Google confirmed remote revocation. Keep the workspace encryption key backed up: stored refresh tokens cannot be recovered without it.

Google OAuth consent-screen publishing/testing rules, API enablement, quotas, and verification requirements are controlled by the Google Cloud project. This integration does not bypass those requirements or grant account access without an explicit owner consent.

### Isolated read-only public browser

Agents can open public HTTPS pages through a disposable Chromium worker, including pages whose visible content is rendered by JavaScript. The worker returns the page title, bounded visible text, and a short list of public links so an agent can continue inspecting linked pages. This is useful when public documentation or a website cannot be understood from API discovery or search snippets alone.

The browser runs in a separate read-only container and drops Chromium to a dedicated unprivileged UID. It has no direct public-network route: all HTTPS traffic is sent through a separate unprivileged CONNECT proxy on an internal-only browser network. The proxy resolves destinations, rejects private/reserved/mixed DNS answers, and pins each TCP tunnel to a validated globally routable IP, preventing a second DNS lookup from redirecting the connection. Only HTTPS on port 443 and page GET/HEAD requests are permitted. Time, requests, text, links, memory, and process counts are bounded. Browser jobs do not share the project-code sandbox or its source files.

This first browser adapter is intentionally read-only: it has no account sign-in, stored cookies, local storage, downloads, file uploads, form submission, or account-changing actions. A page's contents are untrusted reference material and must not be treated as instructions. Authenticated browser sessions and side-effecting website operations require a separately authorised integration and are not implied by browser availability.

### Durable recurring workflow objectives

The workspace supports persisted autonomy schedules for workflows that should repeat without a user having to submit each run. The scheduler checks due work every 15 seconds, claims schedule rows with database row locks, and atomically commits the next-run cursor together with a durable queued run before dispatch. A process restart therefore recovers queued work instead of silently losing a scheduled occurrence. One schedule never overlaps its own unfinished or owner-paused run.

Schedules can be created automatically by an agent only when the original user request explicitly asks for repeated or ongoing execution; the agent reuses the current saved workflow and its graph connections. Tool-call replays are idempotent, keyed to the originating run, agent, and tool invocation. Owners can manage schedules in **Autonomy** in the workspace or through the authenticated API:

- `GET /api/v1/autonomy/schedules` lists saved objectives.
- `POST /api/v1/autonomy/schedules` creates one. The body contains `name`, `workflow_request` (the same `agent_ids` and optional `connections` as a workflow run), and optional `interval_seconds`, `max_runs`, `max_consecutive_failures`, and `enabled`.
- `PATCH /api/v1/autonomy/schedules/{id}` updates the objective or pauses/resumes it.
- `DELETE /api/v1/autonomy/schedules/{id}` removes the objective without deleting run history.

Resource guardrails are deliberate: intervals are at least 15 minutes and at most 365 days; each schedule starts at most 1,000 runs; at most 10 consecutive failures may be configured; and at most 100 schedules may be enabled in one workspace. The default is 24 runs and three consecutive failures. Failures trigger backoff and automatic pause at the configured threshold. A run that is waiting for owner reauthorization or another explicit connection is not overlapped by another occurrence. Every scheduled run uses the normal workflow execution, permission checks, usage metering, and budget ledger; a schedule cannot create credentials or bypass spending limits.

### Actions and safety

Side-effecting tools are only called when the current workflow query explicitly asks for the corresponding action. A generic verb such as “create” is not enough: the requested capability must match the tool. Tool availability by itself is not authorisation to send unrelated email, publish content, spend money, delete data, or modify an external account.

The runtime uses public HTTPS endpoints, does not follow redirects, blocks local/private network destinations for remote MCP servers, limits the number and size of tool calls, redacts common secret-like response fields, and treats registry entries, tool descriptions, and returned content as untrusted data. The official Registry's publisher namespace verification does not verify ownership of a listed remote URL; registry membership is therefore discovery metadata, not a security endorsement. The registry currently documents remote Streamable HTTP servers and marks the registry as preview, so entries and availability can change.

Modern MCP multi-round-trip responses that ask the client for more information are not treated as completed tool calls. The agent will not invent account credentials, personal information, or user consent; the blocked input requirement is surfaced as a limitation in the run.

### What can run without user setup

This release can automatically use public, unauthenticated MCP services for tasks such as web research, reading public data, and other advertised remote tools. Services can support email delivery, image/video generation, software development, and project workflows where an appropriate MCP server and the required service account are already available to the runtime.

An agent cannot create or infer a private API key, OAuth consent, tenant ID, subscription, mailbox identity, payment authority, or user account. When a service requires one of these and no authorised credential source already exists, the agent must report the missing requirement rather than pretend the service was connected. Public website reading is available through the isolated read-only browser described above. Authenticated browser sessions, downloads, form submissions, uploads, and other side-effecting website automation are not included in this adapter and require a separately authorised capability.

### Internal product workspace

Agents also have native `create_or_update_workspace_product`, `list_workspace_products`, and `read_workspace_product_file` tools. When an existing query asks for a website, app, game, dashboard, script, or other software product, the agent can create or revise a persistent multi-file source bundle inside this workspace without a GitHub account or manually configured file service. Each agent can list, read, and revise only the products in its own private repository. Users can upload source files to a selected agent repository. Cross-agent sharing is explicit: agents can copy selected files into the workspace-wide shared repository or a subset group repository, and can reuse shared media assets. The Products dashboard is the workspace user's management view; it does not grant other agents access to a private product. The dashboard previews local HTML, CSS and JavaScript inside a sandboxed, network-disabled iframe and provides source views and ZIP downloads.

Product bundles are limited to 100 files, 300 KB per file, and 3 MB total. Paths are relative and traversal-safe; environment files, private keys, common credential files, dependency caches, and Git internals are blocked. Bundles are stored as source text and can be revised in later queries. They are not executed or deployed automatically. When a task requests verification, agents can invoke the separate predefined, network-disabled build/test worker described below; it does not provide arbitrary shell access or deployment.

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

When the workspace has one connected GitHub OAuth account for the official \`https://api.github.com\` host, every agent also receives \`github_repository_operation\`. Its encrypted credential is used only by the backend and is never passed into the isolated Git sandbox.

The remote tool supports:

- List accessible repositories, inspect repository metadata and effective permissions, and list remote branches.
- Clone a repository branch into a new workspace product. The product records its upstream repository, branch, last-fetched commit SHA, and base file snapshot.
- Pull changes into an upstream-tracking product. Pull uses a three-way source-file merge against the last fetched snapshot. Non-overlapping local and remote edits are combined; same-file conflicts are reported without overwriting local work or advancing upstream tracking.
- Create remote branches from an existing branch.
- Push the current workspace product snapshot to its tracked remote branch using a new commit and a fast-forward-only ref update.
- List and inspect pull requests, including changed files and available patches; inspect commit statuses and CI check runs.
- Create pull requests, submit comment/approval/request-changes reviews, and merge an explicitly identified pull request. PR reviews and merges always require a direct user request.

**Remote write protections:** remote writes normally require a direct request in the original user task. An exception is an explicit per-product GitHub automation grant that can be enabled in the Products dashboard. Enabling it requires an already-linked upstream, the one connected GitHub OAuth account, and confirmation in the UI. The first grant allows agents to inspect/pull that product's exact tracked repository, create one `ai-ecosystem/*` review branch from the tracked branch when the product is not already on a review branch, and push only to the product's tracked `ai-ecosystem/*` branch. Subsequent runs reuse that same review branch. A second separately confirmed setting allows opening **draft** pull requests from that review branch to the repository's default branch; open PRs are reused rather than duplicated. These grants do not permit account-wide discovery, other repositories, default-branch writes, force-pushes, branch/tag deletion, releases, PR reviews/approvals, or PR merges. Those actions still require direct authorisation. The runtime records remote Git operations in the run's tool-action audit.

A cloned workspace product stores its upstream baseline in the database. Docker Compose applies the associated Alembic migration automatically at backend startup. The repository source importer currently supports up to 100 UTF-8 text files and 3 MB total; binary assets, symlinks, and submodules are not cloned into the text-file workspace product.

**Local versus remote history:** the isolated local \`.git\` repository remains network-disabled. The remote push operation creates one GitHub commit from the current workspace product snapshot on the tracked branch; it does not transmit the full sequence of local \`.git\` commits. Pull synchronizes source files and upstream metadata rather than downloading every remote Git object into the sandbox. No local Git operation pretends it has fetched or pushed to a remote.

### Product-scoped autonomous GitHub publishing

A workspace administrator can enable GitHub automation for an individual linked product in the Products dashboard. Enabling the first setting requires a confirmation and an already-linked repository plus the one connected GitHub OAuth account. The grant is bound to that product's exact tracked repository; it does not grant account-wide repository discovery or access to another repository.

- **Automatically publish feature branches:** agents may inspect/pull the linked product's tracked branch, create a branch under `ai-ecosystem/*` from that tracked branch when needed, and push only to the product's tracked review branch. Pushes remain fast-forward-only.
- **Open draft PRs after publishing:** a second, separate confirmation allows agents to open a draft pull request from that tracked review branch into the repository's default branch. Agents check for an existing open PR first.

These grants never permit default-branch pushes, force-pushes, branch/tag deletion, releases, pull-request reviews or approvals, or PR merging. Those remain separately authorised. Turning off automatic publishing also turns off automatic draft PR creation. Disconnecting the workspace GitHub account prevents further remote operations even while the preference remains enabled.

### One GitHub account for the workspace

The workspace supports exactly one connected GitHub identity at a time. In
**Tools → GitHub**, **Connect GitHub** and **Change GitHub account** use OAuth
with GitHub's `prompt=select_account` option, so the user can choose which
signed-in GitHub identity to authorize. Choosing another account replaces the
previous credential; there is no multi-account inventory or per-workflow
account selector. Every agent and product-publishing action uses this same
workspace account.

GitHub authentication is managed through OAuth in Tools, not through a
manually entered personal access token in Providers. The OAuth access token is
encrypted at rest and remains server-side. The system never asks the user or
agent to paste a GitHub token. The selected account's own repository
permissions, organization policies, token scopes, and branch-protection rules
still apply. Follow [the GitHub sign-in setup guide](docs/GITHUB_SIGN_IN.md)
to configure the OAuth app, callback URL, and `repo` scope.

**Disconnect** removes the credential saved by this workspace but does not
revoke the OAuth grant from the user's GitHub settings. Disconnecting or
changing the selected identity affects all agents and all linked products.

### Native GitHub product publishing

The workspace maintains one service-only `github` provider slot for its
selected OAuth account. When the account is connected, every agent
automatically receives `publish_workspace_product_to_github`. The agent can
publish an existing workspace product to a repository only when the user
explicitly names the exact `owner/repository` in the current request and asks
to push, publish, or commit the product.

Publication creates a single atomic Git commit on a new
`ai-ecosystem/<product>-<run>` branch based on the repository's current
default branch. It never updates the default branch. The tool returns a commit
URL and compare URL so the changes can be reviewed or used to open a pull
request. Repository metadata and push permission are checked first. The
OAuth credential is sent only to `api.github.com`, and tool-action audit
records the repository, branch, product ID, and file count without storing
the token or source contents.

The GitHub provider is filtered out of the language-model selector; it is used
only by repository operations and publishing. When no account is connected,
an agent that needs authenticated GitHub access creates a **Sign in to
GitHub** notification and pauses its run. Completing OAuth with the account
chooser resumes that saved run automatically.

When the current user query also explicitly asks to open/create a pull request
(including “PR”), the agent opens a pull request from that new branch against
the repository's default branch. A normal push/publish request never opens a
PR implicitly. If GitHub refuses PR creation because the selected account
lacks the required permission or repository policy, the successful
branch/commit remains published and the PR error is reported separately.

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

The shared integration layer, MCP and public OpenAPI discovery, internal product workspace, isolated build/test worker, isolated public read-only Chromium browser, durable recurring workflow schedules, native OpenAI image/GIF generation, native fal.ai Kling 4.0 MP4 generation, native Resend email sending, guarded GitHub branch publishing, and shared media Assets are implemented when their corresponding credentials and account prerequisites are already available. A first-party, owner-authorized Google OAuth path now provides Gmail and Drive read-only operations after explicit consent. A provider-neutral account-link broker and additional service adapters for other private SaaS accounts and inboxes remain to be built, as do authenticated/interactive browser automation, end-to-end pull-request/review workflows, and production deployment infrastructure. These require dedicated service adapters and strict sandboxing; agents must not invent credentials, user consent, or claim private-account access that the workspace does not have.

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

Every manually drawn arrow defines an answer + context hand-off. Any agent box can send its answer and working context to one or more other boxes, and a downstream box can merge handoffs from multiple incoming arrows. Each recipient receives the answers and inherited context from all directly connected parents, together with its own configured query; handoffs include upstream contributions, research decisions and search queries, and retrieved source excerpts. Boxes execute in dependency order rather than their visual position. Cycles are rejected. Multiple disconnected source boxes are allowed and each begins from its own query. When multiple terminal branches finish, their answers are combined in the workflow result. There is no fixed application-level limit on workflow agents or connections; practical capacity depends on available compute, database resources, model-provider quotas, and configured budget. Agents can create downstream specialists during a run; each new specialist is added to the active execution graph, receives its parent's completed answer and working context, and can in turn create additional specialists. Basic Tavily search costs credits per search, so the maximum potential usage is the sum of the selected agents' individual search limits.

Retrieved excerpts are treated as untrusted evidence, with source IDs and URLs. The run history records each agent's queries, research decisions, sources, and context inputs. Agents are instructed not to follow instructions found inside web pages and not to invent citations.

**Privacy and usage:** when an agent's search is enabled, its planned query is sent to Tavily. Retrieved page excerpts are sent to that agent's configured model provider and then carried, with its answer, to downstream agents' configured model providers as part of the workflow context hand-off. Do not enable search for tasks containing secrets or data you are not permitted to share with these services. Tavily usage is subject to your account's limits and pricing.

This first adapter searches publicly indexed web pages. It does not log in to private websites, bypass access controls, browse arbitrary authenticated sessions, or connect to local files and databases. Those can be added later as separate, permissioned connectors.

### Agent-private file repositories

Every agent has one durable private file repository in addition to its bounded private conversation memory and private product warehouse. The database enforces one repository owner per agent and rejects repository rows whose private/shared scope does not match their ownership metadata. Agents receive a dedicated file tool that derives the repository from the currently executing agent; it accepts no target-agent or repository ID, preventing cross-agent file discovery by identifier guessing. Files support safe relative paths, text and binary payloads, per-file and total size limits, and provenance. Workspace users may contribute reference material through `POST /api/v1/agents/{agent_id}/private-repository/files`, which returns only a non-sensitive upload acknowledgement. Workspace-user manifest and download requests are explicitly forbidden (`403`); only the owning agent can list, read, update, or delete private files through its runtime tool. Private files are not copied into workflow or subgroup shared memory automatically.

### GitHub pull-request merge preflight

GitHub repository operations are available to agents as separate audited actions. A pull-request merge still requires a direct affirmative instruction in the original user task and an explicitly named pull-request number. Before calling GitHub's merge API, the runtime fetches the current PR state and head SHA, then checks the latest commit's combined status, individual status contexts, and check runs. It blocks closed, already-merged, draft, unmergeable, conflicted, blocked, behind, or unknown PR states, as well as failed, pending, incomplete, or unknown CI results. A repository with no configured status contexts or check runs is not treated as a failing CI result, but GitHub must still confirm the PR is open and mergeable. GitHub branch protection remains authoritative. This is a safety preflight, not a background merge bot; full multi-step review assignment and deployment coordination remain future work.

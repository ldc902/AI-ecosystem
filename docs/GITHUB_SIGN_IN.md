# GitHub account connection

AI Ecosystem stores **one GitHub account for the entire workspace**. The account
is shared by all agents and is used by both direct GitHub operations and
GitHub repository publishing.

## Choose an account

In **Tools → GitHub**, select **Connect GitHub** or **Change GitHub account**.
AI Ecosystem sends GitHub's OAuth authorization request with
`prompt=select_account`, which forces GitHub's account picker to appear. Pick
the GitHub identity that should own the workspace's repository operations and
approve access.

Only one identity is saved at a time. Connecting a different identity replaces
the previous credential; the app does not keep a list of connected GitHub
accounts or let separate workflows choose different identities. Changing or
disconnecting the account affects every agent and every product that uses
GitHub.

The same OAuth start route is used by the agent's **Sign in to GitHub**
notification. When an agent needs authentication, its run pauses, the user
chooses an account, and the saved run resumes after the OAuth callback. The
agent never asks for a personal access token.

**Disconnect** in Tools removes the saved credential from this workspace. It
does not revoke the AI Ecosystem OAuth grant on GitHub; to revoke that grant as
well, remove AI Ecosystem from GitHub **Settings → Applications → Authorized
OAuth Apps**.

## Configure the OAuth app

1. In GitHub, open **Settings → Developer settings → OAuth Apps → New OAuth App**.
2. Set the application homepage to the public AI Ecosystem URL.
3. Set the authorization callback URL to the URL ending in
   `/api/v1/auth/github/callback` on your HTTPS AI Ecosystem host.
4. Copy the OAuth app client ID and generate a client secret.
5. Add these values to the backend environment and restart the service:

   - `GITHUB_OAUTH_CLIENT_ID`
   - `GITHUB_OAUTH_CLIENT_SECRET`
   - `GITHUB_OAUTH_REDIRECT_URI` (must exactly match the callback URL)
   - `PUBLIC_APP_URL` (the public frontend origin, without an API path)

The authorization flow requests GitHub `repo` scope. The chosen account can
access only repositories permitted by its own repository permissions,
organization policies, and branch-protection rules. OAuth does not bypass
those restrictions.

The OAuth state is held in a short-lived, HTTP-only, same-site cookie. The
exchanged access token is encrypted with the workspace `ENCRYPTION_KEY`
before storage. The client secret stays in the backend environment and is
never sent to the browser or an agent/model.

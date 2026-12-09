# Interactive GitHub sign-in

AI Ecosystem can request GitHub authentication at the point an agent needs to list
repositories, create a branch, publish a commit, or open a pull request. The agent
creates a service notification in the workspace. Choose **Sign in to GitHub** to
authorize the app; after authorization, the original run resumes automatically
from its saved checkpoint. Do not resubmit the task.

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

The authorization flow requests GitHub `repo` scope, rather than asking you to
paste a personal access token or select one repository. This enables work with
repositories your signed-in account can access. GitHub account permissions,
organization policies, protected-branch rules, and review requirements still apply.
Signing in does not bypass them.

The OAuth state is held in a short-lived, HTTP-only, same-site cookie. The exchanged
access token is encrypted with the workspace `ENCRYPTION_KEY` before storage.
The client secret stays in the backend environment and is never sent to the browser.

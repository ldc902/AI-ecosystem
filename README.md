# AI Ecosystem

A self-hosted multi-agent workspace for configuring model providers, specialist agents, and collaborative runs.

## Run locally with Docker Compose

1. Copy `.env.example` to `.env`.
2. Set a unique `POSTGRES_PASSWORD`. For production, also configure `APP_ENV`, `APP_API_KEY`, and a securely backed-up `ENCRYPTION_KEY`.
3. Start the application:

   ```bash
   docker compose up --build -d
   ```

4. Open http://localhost:8080.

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

4. Open Workspace. The **Search the web for each agent** option becomes available when the backend detects the key. It is enabled by default and can be switched off for an individual run.

Each selected agent runs a separate basic-search query shaped by the user's task and that agent's role. Basic search costs one Tavily API credit per agent search; a run with six agents therefore uses up to six search credits. The adapter requests up to five result pages with extracted Markdown content and detected publication/update dates. Retrieved excerpts are included as untrusted evidence, with stable citation IDs and source URLs. The run trace records the search query and source list. Agents are instructed not to follow instructions found inside web pages and not to invent citations. Consensus synthesis reuses a deduplicated set of up to 12 sources rather than searching again.

**Privacy and usage:** when web research is enabled, the task text and agent role/description are sent to Tavily as search queries. Search results are then sent to the selected model providers as part of the agent context. Do not enable web research for prompts containing secrets or data you are not permitted to share with these services. Tavily usage is subject to your account's limits and pricing.

This first adapter searches publicly indexed web pages. It does not log in to private websites, bypass access controls, browse arbitrary authenticated sessions, or connect to local files and databases. Those can be added later as separate, permissioned connectors.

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

4. Open **Agent workflow** and create a **Question / start box**. Its user question becomes the task that starts the workflow.
5. Create one or more **Specialist boxes**, then drag them from the agent library onto the grid canvas. Move each box freely to lay out the diagram; curved arrows connect the nodes in execution order. Drag the bottom-right corner of an individual node to zoom that box from 70% to 150%; node scale and position are saved in the current browser. The question box is the source and cannot receive an incoming arrow.

Each agent box owns its research setting. Configure **Allow search**, **Maximum searches**, and (on the question/start box) optional **Research instructions** when creating or editing it. Each agent's assigned model plans its own searches, reviews its retrieved evidence, and decides whether to search again within its own limit. The shared Tavily adapter only executes the query and retrieves pages.

The arrows define a sequential hand-off: the first box supplies the question, and each following agent receives the immediately preceding box's answer plus the working context that box used. This context includes the original task, inherited upstream contributions, that agent's research decisions and search queries, and retrieved source excerpts. The next hand-off carries that accumulated context forward alongside the new answer. The final agent's answer is returned as the workflow result. A workflow can contain one question/start box followed by up to 11 specialist boxes. Basic Tavily search costs credits per search, so the maximum potential usage is the sum of the selected agents' individual search limits.

Retrieved excerpts are treated as untrusted evidence, with source IDs and URLs. The run history records each agent's queries, research decisions, sources, and context inputs. Agents are instructed not to follow instructions found inside web pages and not to invent citations.

**Privacy and usage:** when an agent's search is enabled, its planned query is sent to Tavily. Retrieved page excerpts are sent to that agent's configured model provider and then carried, with its answer, to downstream agents' configured model providers as part of the workflow context hand-off. Do not enable search for tasks containing secrets or data you are not permitted to share with these services. Tavily usage is subject to your account's limits and pricing.

This first adapter searches publicly indexed web pages. It does not log in to private websites, bypass access controls, browse arbitrary authenticated sessions, or connect to local files and databases. Those can be added later as separate, permissioned connectors.

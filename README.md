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
5. Create one or more **Specialist boxes**, then drag them from the agent library onto the grid canvas. Move each box freely to lay out the diagram. To create an arrow, drag a box's right-side output dot to a specialist's left-side input dot. A source can connect to several specialists, and a specialist can receive arrows from several sources. Drag the bottom-right corner of an individual node to zoom that box from 70% to 150%. Node selection, positions, sizes, and arrows are automatically saved to the workspace database and restored when the page is refreshed or opened in another browser. The question box is the source and cannot receive an incoming arrow. Click an arrow to remove it. Existing browser-only layouts are imported into the database once when no saved database diagram exists.

The Agent workflow editor stores one shared diagram for this self-hosted workspace in the PostgreSQL `workflow_diagrams` table. It persists selected agent IDs, each box's canvas position and zoom level, and every directed arrow. Changes are automatically saved to the database; reopening or refreshing the page loads the database version. Existing browser-only layouts are imported once only when no database diagram has been saved yet. The backend container runs Alembic migrations on startup, and the Compose `postgres_data` volume keeps the database across container rebuilds. Avoid `docker compose down -v` unless you intend to delete the database volume.

Each agent box owns its research setting. Configure **Allow search**, **Maximum searches**, and (on the question/start box) optional **Research instructions** when creating or editing it. Each agent's assigned model plans its own searches, reviews its retrieved evidence, and decides whether to search again within its own limit. The shared Tavily adapter only executes the query and retrieves pages.

Each agent also has its own **Maximum output tokens** setting (128–4,096; default 1,200), configurable when creating or editing that agent. The setting controls the maximum generated response length for that agent, including its question/start response; it does not limit prompt or inherited-context input tokens, and provider/model limits still apply. Research-planning calls are capped by the same agent setting (up to 512 tokens).

Every manually drawn arrow defines an answer + context hand-off. A question/start box can fan out to multiple specialists. A specialist can pass its answer and working context to several other specialists, and a downstream specialist can merge handoffs from multiple incoming arrows. Each recipient receives the answers and inherited context from all directly connected parents; the handoffs include the original task, upstream contributions, research decisions and search queries, and retrieved source excerpts. Nodes execute in dependency order rather than their visual position. Cycles are rejected, and every specialist must be reachable from the question/start box. When multiple terminal branches finish, their answers are combined in the workflow result. A workflow can contain one question/start box and up to 11 specialist boxes. Basic Tavily search costs credits per search, so the maximum potential usage is the sum of the selected agents' individual search limits.

Retrieved excerpts are treated as untrusted evidence, with source IDs and URLs. The run history records each agent's queries, research decisions, sources, and context inputs. Agents are instructed not to follow instructions found inside web pages and not to invent citations.

**Privacy and usage:** when an agent's search is enabled, its planned query is sent to Tavily. Retrieved page excerpts are sent to that agent's configured model provider and then carried, with its answer, to downstream agents' configured model providers as part of the workflow context hand-off. Do not enable search for tasks containing secrets or data you are not permitted to share with these services. Tavily usage is subject to your account's limits and pricing.

This first adapter searches publicly indexed web pages. It does not log in to private websites, bypass access controls, browse arbitrary authenticated sessions, or connect to local files and databases. Those can be added later as separate, permissioned connectors.

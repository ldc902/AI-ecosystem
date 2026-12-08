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

4. Open **Agent workflow** and create a single-format **Agent box**. Each box has its own agent name, specialist role, provider, model ID, short description, query, search setting, maximum searches, and optional research instructions.
5. Add boxes to the grid and move them freely. Every box has both an input port and an output port, so any box can be a source, a target, or both. Drag a box's right-side output dot to any other box's left-side input dot to create a directed arrow. A source can fan out to several boxes, and a target can merge context from several sources. Boxes without incoming arrows start from their own queries. Drag the bottom-right corner of an individual node to zoom that box from 70% to 150%. Node selection, positions, sizes, and arrows are automatically saved to the workspace database and restored when the page is refreshed or opened in another browser. Click an arrow to remove it. Existing browser-only layouts are imported into the database once when no saved database diagram exists.

The Agent workflow editor stores one shared diagram for this self-hosted workspace in the PostgreSQL `workflow_diagrams` table. It persists selected agent IDs, each box's canvas position and zoom level, and every directed arrow. Changes are automatically saved to the database; reopening or refreshing the page loads the database version. Existing browser-only layouts are imported once only when no database diagram has been saved yet. The backend container runs Alembic migrations on startup, and the Compose `postgres_data` volume keeps the database across container rebuilds. Avoid `docker compose down -v` unless you intend to delete the database volume.

Each agent box owns its query and research settings. Configure **Allow search**, **Maximum searches**, and optional **Research instructions** when creating or editing any box. Each agent's assigned model plans its own searches, reviews its retrieved evidence, and decides whether to search again within its own limit. The shared Tavily adapter only executes the query and retrieves pages.

Each agent also has its own **Maximum output tokens** setting (128–4,096; default 1,200), configurable when creating or editing that agent. The setting controls the maximum generated response length for that agent, including its question/start response; it does not limit prompt or inherited-context input tokens, and provider/model limits still apply. Research-planning calls are capped by the same agent setting (up to 512 tokens).

Every manually drawn arrow defines an answer + context hand-off. Any agent box can send its answer and working context to one or more other boxes, and a downstream box can merge handoffs from multiple incoming arrows. Each recipient receives the answers and inherited context from all directly connected parents, together with its own configured query; handoffs include upstream contributions, research decisions and search queries, and retrieved source excerpts. Boxes execute in dependency order rather than their visual position. Cycles are rejected. Multiple disconnected source boxes are allowed and each begins from its own query. When multiple terminal branches finish, their answers are combined in the workflow result. A workflow can contain up to 12 agent boxes. Basic Tavily search costs credits per search, so the maximum potential usage is the sum of the selected agents' individual search limits.

Retrieved excerpts are treated as untrusted evidence, with source IDs and URLs. The run history records each agent's queries, research decisions, sources, and context inputs. Agents are instructed not to follow instructions found inside web pages and not to invent citations.

**Privacy and usage:** when an agent's search is enabled, its planned query is sent to Tavily. Retrieved page excerpts are sent to that agent's configured model provider and then carried, with its answer, to downstream agents' configured model providers as part of the workflow context hand-off. Do not enable search for tasks containing secrets or data you are not permitted to share with these services. Tavily usage is subject to your account's limits and pricing.

This first adapter searches publicly indexed web pages. It does not log in to private websites, bypass access controls, browse arbitrary authenticated sessions, or connect to local files and databases. Those can be added later as separate, permissioned connectors.

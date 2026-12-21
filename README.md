# AI Ecosystem

A self-hosted, multi-agent workspace for creating general-purpose agents, connecting them into directed workflows, delegating bounded work to child agents, and running supervised or unsupervised operations. It also includes evidence-gated income-opportunity workflows and a verified payout ledger.

## Start the stack

Requirements: Docker Engine with the Compose plugin, and a machine with enough memory for PostgreSQL, the API, the frontend, and optional browser/sandbox workers.

```bash
cp .env.example .env
```

Before starting, set fresh values in `.env`:

- `POSTGRES_PASSWORD`: a strong database password.
- `APP_API_KEY`: an application access key (at least 32 characters in production).
- `ENCRYPTION_KEY`: a Fernet key used to encrypt saved integration credentials. Generate one with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Generate an application key with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Keep both keys backed up securely: losing the encryption key prevents decryption of credentials already stored in the database.

Start the application:

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f backend
```

Open the workspace at [http://localhost:8080](http://localhost:8080). The frontend is exposed on port 8080; the API and database are internal Compose services.

Check service and kernel readiness:

```bash
curl -fsS http://localhost:8080/api/v1/health
# When APP_API_KEY is configured:
curl -i -H "Authorization: Bearer $APP_API_KEY" http://localhost:8080/api/v1/readiness
```

The health route is public. The readiness route uses the normal API-key middleware; omit the authorization header only when no application key is configured.

The readiness report distinguishes infrastructure readiness from execution readiness. A running database and current migrations make the service healthy; at least one enabled agent and one configured language-model provider (a saved API credential or a configured local Ollama endpoint) are also required before workflows can execute. Connected tools and shared repositories are reported as configuration inventory, not treated as prerequisites for basic local operation.

## First-use setup

1. Open **Tools** and configure at least one language-model provider, or enable the optional local Ollama profile.
2. Create one or more general-purpose agents. Each agent can work independently or participate in a directed workflow.
3. Connect tools and grant only the operations each agent should use. A discovered integration is not automatically authorized for every agent.
4. Add workflow connections. A source agent receives its run query; downstream agents receive handoffs from their connected upstream agents.
5. Choose the workflow mode. Unsupervised is the configured default; supervised mode adds an independent review stage and a user approval/revision gate.
6. Use the agent and shared repositories to provide persistent knowledge. Agent-private repositories and private memory remain separate from shared workflow context.

## Optional local model runtime

The local Ollama service is an optional Compose profile:

```bash
docker compose --profile local-ai up --build -d
```

Pull a model into the Ollama service and configure the corresponding `ollama/<model>` provider/model in the workspace. GPU acceleration is host-dependent and is not configured automatically by this Compose file.

## Operations and deployment

- Backend migrations run before Uvicorn starts in the backend container.
- PostgreSQL data, browser jobs, sandbox jobs, and optional Ollama models use named Compose volumes.
- The sandbox has no network access. Browser egress is routed through the browser proxy; the browser worker is isolated on a private network.
- For production, set `APP_ENV=production`, configure HTTPS and an external reverse proxy, restrict `CORS_ORIGINS` to exact trusted origins, use managed secrets, back up PostgreSQL and the encryption key, and monitor both health endpoints and container logs.
- Review [the architecture and owner-requirement map](docs/ARCHITECTURE.md) and [the current project status](docs/PROJECT-STATUS.md).

The owner’s mandatory requirements remain in [docs/direct-instructions-from-the-owner.md](docs/direct-instructions-from-the-owner.md).

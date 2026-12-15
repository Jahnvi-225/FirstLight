# FirstLight

**AI-assisted DevOps incident investigation platform.** FirstLight investigates production incidents by collecting real evidence from a project's own monitoring stack — metrics, logs, health endpoints, and deployment history — then produces cited root-cause reports. Strictly **read-only**: it observes, it never modifies.

Works with **any project**: register Prometheus, Loki, an app health endpoint, and GitHub per project — no per-app code required.

## What it does

- **Multi-tenant projects** — each project configures its own integrations (credentials encrypted at rest) and is fully isolated per user.
- **Automatic metric discovery** — reads the project's Prometheus catalog and maps metrics to standard capabilities; no hand-written PromQL.
- **Investigations** — pick an incident type, describe it, set a window; an async LangGraph engine collects evidence, tests hypotheses deterministically, and writes a report with confidence, timeline, citations, and recommendations.
- **Evidence-first AI** — optional LLM (Gemini) assists reasoning but can never override deterministic scoring or invent evidence.
- **Live dashboards** — project-scoped metric charts, integration status, investigation history.

## Stack

| Layer | Tech |
|---|---|
| Frontend | Next.js 15 · TypeScript · Tailwind · Recharts |
| Backend | Python · FastAPI · LangGraph · MCP (read-only tools) |
| Data | PostgreSQL (Supabase) · SQLAlchemy async · Alembic |
| Infra | Docker Compose · self-hosted GitHub Actions runner |

## Quick start (local)

```powershell
# backend  → http://localhost:8000  (docs: /docs)
cd backend
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env    # fill DATABASE_URL (Supabase), JWT_SECRET, ENCRYPTION_KEY
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn src.main:app --port 8000

# frontend → http://localhost:3002
cd frontend
npm install
copy .env.local.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Register an account → **Projects → Add Project** → enter your Prometheus/Loki/health/GitHub URLs → **Auto-detect** metrics → run an investigation.

## Production deploy

Single VPS, one compose file — see **[deploy/VPS-SETUP.md](deploy/VPS-SETUP.md)**:

```bash
cp .env.production.example .env   # fill values
docker compose -f docker-compose.prod.yml --env-file .env up -d --build
```

CI: `.github/workflows/deploy.yml` runs on a **self-hosted runner** on the VPS — push to `main` deploys automatically using GitHub secrets (no SSH keys).

## Repository layout

```
backend/    FastAPI app, LangGraph agent, MCP server, connectors, persistence, tests, evaluation/
frontend/   Next.js dashboard (public auth pages + authenticated app)
deploy/     VPS setup runbook
docs/       FIRSTLIGHT.md (platform doc) · CASE-STUDY.md
.github/    self-hosted-runner deploy workflow
docker-compose.prod.yml   production stack (backend + frontend only)
```

## Documentation

- **[docs/FIRSTLIGHT.md](docs/FIRSTLIGHT.md)** — full platform documentation (architecture, API, security model)
- **[docs/CASE-STUDY.md](docs/CASE-STUDY.md)** — project case study
- **[backend/docs/agent_architecture.md](backend/docs/agent_architecture.md)** — investigation engine deep-dive
- **[backend/docs/investigation_evaluation.md](backend/docs/investigation_evaluation.md)** — evaluation framework + results
- **[backend/README.md](backend/README.md)** · **[frontend/README.md](frontend/README.md)**

## Testing

```powershell
cd backend; pytest     # ~296 tests, all external HTTP mocked
```

## License

Private / internal project.

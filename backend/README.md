# FirstLight Backend (OpsPilot)

FastAPI backend for **FirstLight** — an agentic DevOps incident-investigation platform. It observes external systems **read-only** through their HTTP APIs (Prometheus, Loki, app health, GitHub) and runs a LangGraph investigation engine that collects evidence, tests hypotheses, and produces cited root-cause reports.

The monitored demo target is **ShopPulse** (`../Dummy_Project`), but the engine is project-agnostic: each project supplies its own integration endpoints and metric mappings.

## Tech stack

Python 3.12+ · FastAPI · Uvicorn · SQLAlchemy async + Alembic · Supabase Postgres · LangGraph · MCP (Streamable HTTP) · HTTPX · Pydantic v2 · PyJWT · Fernet (credential encryption) · optional Gemini LLM

## Project structure

```
backend/
├── src/
│   ├── main.py                  # FastAPI app factory/entrypoint (API + embedded worker)
│   ├── api/
│   │   ├── routes/              # auth, projects, investigations, metrics, logs,
│   │   │                        # shoppulse, github, health (legacy routers admin-gated)
│   │   └── deps.py              # get_current_user, require_admin
│   ├── agent/                   # LangGraph investigation engine
│   │   ├── graph.py  runner.py  state.py  context.py  report.py
│   │   ├── nodes/               # initialize→classify→plan→collect→correlate→
│   │   │                        # evaluate→root_cause→recommendations→finalize
│   │   ├── tools/               # MCP executor (budget/cache/timeouts) + query plans
│   │   ├── hypotheses/          # deterministic template library + gating
│   │   └── llm/                 # optional provider abstraction (Gemini today)
│   ├── connectors/              # prometheus, loki, shoppulse, github, http health
│   ├── services/                # project_config (context resolver), metric_discovery,
│   │                            # auth, encryption, investigation queue/worker
│   ├── persistence/             # SQLAlchemy models, repository, Alembic migrations
│   ├── schemas/                 # pydantic request/response models
│   └── config/settings.py       # pydantic-settings (env-driven)
├── tests/                       # pytest — agent/, api/, jobs/, persistence/
├── evaluation/                  # repeatable investigation-quality eval framework
├── alembic/                     # DB migrations
└── docs/                        # agent_architecture.md, investigation_evaluation.md
```

See `docs/agent_architecture.md` for the full engine design and `../docs/FIRSTLIGHT.md` for the combined platform doc.

## Setup (Windows PowerShell)

```powershell
cd C:\Users\JahnviD\FirstLight\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env    # fill in values
```

Required `.env` keys (see `.env.example`):

```env
DATABASE_URL=postgresql+asyncpg://...@...pooler.supabase.com:6543/postgres  # Supabase — only DB, no local fallback
JWT_SECRET=...            # strong random
ENCRYPTION_KEY=...        # Fernet key for project integration credentials
ADMIN_EMAILS=jahnvi.mechlin11@gmail.com   # comma-separated; gates legacy global target
FRONTEND_ORIGINS=http://localhost:3002
# optional LLM:
LLM_ENABLED=false
GEMINI_API_KEY=...
# legacy env-global ShopPulse target (admin-only):
PROMETHEUS_URL=...  LOKI_URL=...  SHOPPULSE_API_URL=...  SHOPPULSE_DEMO_TOKEN=...
GITHUB_REPO_OWNER=...  GITHUB_REPO_NAME=...  GITHUB_BRANCH=main  GITHUB_TOKEN=...
```

Run:

```powershell
.\.venv\Scripts\python -m alembic upgrade head   # apply migrations (once / on deploy)
.\.venv\Scripts\python -m uvicorn src.main:app --port 8000
```

- API: http://localhost:8000 · Swagger: http://localhost:8000/docs · MCP: http://localhost:8000/mcp/

## Auth & projects

- `POST /api/v1/auth/register` / `login` → JWT bearer; `GET /api/v1/auth/me` returns `is_admin`.
- **Projects** (`/api/v1/projects`) are the unit of isolation: each holds up to 4 integrations — `prometheus`, `loki`, `app_health`, `github` — with credentials Fernet-encrypted at rest (write-only via API).
- Integration endpoints: `PUT /{id}/integrations/{type}` auto-probes and stores real connection status; `POST /{id}/integrations/{type}/test` re-checks; `POST /{id}/detect-metrics` auto-maps the project's Prometheus catalog into metric capabilities.
- `GET /{id}/metrics/query-range` runs project-scoped PromQL range queries (dashboard charts) — same ownership rules as investigations.
- Investigations (`/api/v1/investigations`) require `project_id` for non-admins; project-less runs are admin-only. List/detail/status enforce ownership (404 cross-user).
- Legacy global routers (`/metrics`, `/logs`, `/shoppulse`, `/github`) require admin — they expose the env-global ShopPulse demo target only.

## Investigation engine

LangGraph pipeline: `initialize → classify → plan → collect_{metrics,logs,app_health,deploy} → correlate → evaluate → root_cause → recommendations → finalize`, with bounded re-planning (max 2 iterations, 40 tool calls). Connectors resolve **per project** via a signed context JWT; the MCP server is the only tool surface (read-only).

- **Capabilities**: 12 standard metric concepts (`http_error_rate`, `database_query_duration`, …) mapped to PromQL per project via `context.metrics.mappings` or auto-detection.
- **Evaluation**: deterministic rule functions score hypotheses (capability signals first, `shoppulse_*` names as fallback); optional LLM may only narrate/promote with valid evidence citations — never overrides confidence.
- **LLM**: `LLM_ENABLED=false` → fully deterministic. Gemini provider is optional.

Full details: `docs/agent_architecture.md`.

## Tests

```powershell
pytest          # ~296 tests — all HTTP mocked, no live services needed
```

Evaluation framework (live fault scenarios, requires ShopPulse stack):

```powershell
.\.venv\Scripts\python -m evaluation.runner --mode deterministic --live
```

See `docs/investigation_evaluation.md` for methodology and results.

## Deployment

One-VPS production stack: root `docker-compose.prod.yml` + `backend/Dockerfile` (runs `alembic upgrade head` then uvicorn with embedded worker). Secrets via server `.env` — see `../deploy/VPS-SETUP.md` and `../.env.production.example`.

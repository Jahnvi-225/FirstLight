# FirstLight (OpsPilot)

**FirstLight** is a multi-user, project-scoped DevOps observability and incident-investigation platform. It investigates applications — starting with the **ShopPulse** demo e-commerce stack in `Dummy_Project/` — through read-only integrations with Prometheus, Loki, application health endpoints, and GitHub. It never writes to, restarts, or modifies any observed system.

ShopPulse is the *monitored target*; FirstLight is the *investigator*. They are separate systems.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│  Browser — Next.js 15 frontend (localhost:3002)                  │
│  Landing/auth → project picker → dashboard (project-scoped)      │
└──────────────┬──────────────────────────────────────────────────┘
               │ REST + JWT
┌──────────────▼──────────────────────────────────────────────────┐
│  FastAPI backend (localhost:8000)                                │
│                                                                  │
│  ┌─ API ──────────────────────────────────────────────────────┐  │
│  │ auth · projects · investigations · metrics · logs ·        │  │
│  │ github · shoppulse · health                                 │  │
│  └────────────────────────────────────────────────────────────┘  │
│                                                                  │
│  ┌─ Investigation engine (LangGraph) ─────────────────────────┐  │
│  │ initialize → classify → plan → collect_{metrics,logs,       │  │
│  │ app_health,deploy} → correlate → evaluate → (bounded        │  │
│  │ refine ≤2) → root_cause → recommendations → finalize        │  │
│  │                                                             │  │
│  │ hypothesis templates (capability-gated) + optional LLM      │  │
│  └────────────────────────────────────────────────────────────┘  │
│                                                                  │
│  ┌─ MCP server (read-only tools) ─────────────────────────────┐  │
│  │ prometheus · loki · github · shoppulse · app_health         │  │
│  │ per-project connectors via signed context token            │  │
│  └────────────────────────────────────────────────────────────┘  │
│                                                                  │
│  ┌─ Persistence (PostgreSQL / Supabase) ──────────────────────┐  │
│  │ users · projects · integrations (Fernet-encrypted creds)   │  │
│  │ investigations · evidence · reports · async job queue      │  │
│  └────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
               │ read-only HTTP probes
   ┌───────────┼────────────┬──────────────┐
   ▼           ▼            ▼              ▼
 Prometheus  Loki      App health     GitHub API
 (:9090)    (:3100)    (:3000)        (api.github.com)
```

### Key directories

| Path | Contents |
|---|---|
| `backend/src/api/routes/` | FastAPI routers (auth, projects, investigations, metrics, logs, github, shoppulse, health) |
| `backend/src/agent/` | LangGraph workflow: `graph.py`, `state.py`, `runner.py`, `nodes/`, `tools/`, `hypotheses/`, `llm/` |
| `backend/src/mcp_server/` | Read-only MCP tools + per-project connector resolution |
| `backend/src/services/` | `project_config.py` (context resolver), `crypto.py` (Fernet), `auth.py` (JWT/bcrypt) |
| `backend/src/persistence/` | SQLAlchemy models + repository + Alembic migrations |
| `backend/src/jobs/` | Async investigation worker (DB-backed queue) |
| `frontend/src/app/(app)/` | Authenticated pages: dashboard, projects, incidents, investigations, infrastructure, settings |
| `frontend/src/app/(public)/` | Landing, login, register |
| `Dummy_Project/` | ShopPulse — the monitored demo app (separate system) |

---

## Core concepts

### Users & projects

- Email/password auth (JWT access tokens, bcrypt hashing). Register → `/projects` picker.
- **Projects** are the unit of isolation: each has an environment, description, `profile`, optional `context` JSON (architecture, metric mappings, log config, thresholds), and integrations.
- **Integrations**: `prometheus`, `loki`, `app_health`, `github` — endpoint URL + auth type; credentials encrypted at rest (Fernet) and write-only via API.
- Ownership enforced server-side: users can only see/run their own projects and investigations (404 otherwise).
- Project switching happens **only** on the Projects page — no sidebar dropdown.

### Investigation profiles

| Profile | Meaning |
|---|---|
| `shoppulse` | Knows ShopPulse's `shoppulse_*` metric schema, fault catalog, app health endpoints. Enables fault-injection hypotheses. |
| `generic` | Universal probes only (`up`, series count, log error scans, health ping, commits). Capability-driven queries activate when the project supplies metric mappings. |

Users never pick a profile in the UI — new projects default to `generic`; `shoppulse` is set via API/seed for the demo project.

### Metric capability layer

Investigations reason about **capabilities**, not metric names:

`http_request_rate` · `http_error_rate` · `http_request_latency` · `database_query_duration` · `database_connection_pressure` · `cpu_utilization` · `memory_utilization` · `network_activity` · `background_job_failures` · `background_job_duration` · `payment_request_rate` · `payment_failure_rate` · `payment_latency`

- `queries.py` holds built-in ShopPulse mappings + per-project overrides from `project.context.metrics.mappings`.
- Unmapped capability → empty result set (honestly absent — never treated as zero/healthy).

### Hybrid hypothesis engine

- `src/agent/hypotheses/templates.py` — 27 deterministic templates across 9 categories (app failures, HTTP errors/latency, DB failures/performance, infra pressure, deployment regressions, external deps, background jobs, ShopPulse fault injection).
- Templates are **capability-gated**: a hypothesis is only seeded if the project can actually test it (required sources + mapped capabilities).
- Optional LLM suggestions for ambiguous incidents — schema-validated, deduplicated, capped; the deterministic evaluator remains the sole authority on hypothesis status (`open`/`supported`/`refuted`/`inconclusive`).

### Standard Evidence Model

Every collected item carries: `id`, `source`, `tool`, `query` (exact args), `time_range`, `summary`, `data` (raw payload), plus normalized fields — `evidence_type` (metric/log/health/change/state), `capability`, `service`, `observation` (value/labels/status), `collection_status` (success/empty/error), `project_id`. Normalization happens at the collector boundary; empty results are never reported as healthy.

### LLM assistance (optional)

`LLM_ENABLED=false` by default → `DisabledProvider`, fully deterministic operation. When enabled with `GEMINI_API_KEY`, Gemini assists at stages: `classify`, `hypotheses`, `evaluate`, `root_cause`, `recommendations` — always schema-validated, evidence-ID-cited, and unable to override deterministic verdicts.

---

## Investigation pipeline

```
POST /api/v1/investigations {description, severity, project_id?, window}
  → persisted as queued job (PostgreSQL queue)
  → worker resolves project config → signed MCP context token
  → LangGraph runs:
      initialize → classify (deterministic keywords + optional LLM)
      → plan (capability-driven tool selection)
      → collect metrics / logs / app health / deploy changes (read-only MCP)
      → correlate → evaluate hypotheses (deterministic scoring)
      → bounded refinement (≤2 iterations, tool budget capped)
      → root cause (abstains when evidence insufficient)
      → recommendations → finalize report
  → report + evidence persisted; UI polls until terminal
```

Budgets: `MAX_ITERATIONS=2`, `TOOL_BUDGET` cap, `MAX_EVIDENCE_ITEMS=200`.

---

## API overview

| Endpoint | Purpose |
|---|---|
| `POST /api/v1/auth/register` · `/login` | JWT auth |
| `GET/POST /api/v1/projects` · `GET/PUT/DELETE /{id}` | Project CRUD (owner-scoped) |
| `PUT /api/v1/projects/{id}/integrations/{type}` | Save integration (auto-probes, encrypted creds) |
| `POST .../integrations/{type}/test` | Re-test connection |
| `GET /api/v1/projects/{id}/status` | Live probe of all integrations |
| `POST /api/v1/investigations` | Queue investigation (202) |
| `GET /api/v1/investigations[?project_id=]` · `/{id}` · `/{id}/status` | List/detail/lightweight poll |
| `GET /api/v1/metrics/*`, `/api/v1/logs/*` | Legacy env-global ShopPulse dashboards |
| `GET /health` | Liveness |

MCP endpoint: `POST /mcp/` — streamable-HTTP, read-only allowlist (12 tools), requires `X-OpsPilot-Context` signed token for project scoping.

---

## Frontend pages

| Route | Purpose |
|---|---|
| `/` | Public landing (light/dark theme) |
| `/login` `/register` | Auth → redirect to `/projects` |
| `/projects` | Project picker: select / add / delete (sole switching surface) |
| `/projects/new` | 2-step wizard: details → integrations (no profile picker) |
| `/dashboard` | Overview stats + recent investigations (project-filtered) |
| `/infrastructure` | Live Prometheus charts, container metrics |
| `/incidents` | Investigation list (project-scoped) |
| `/investigations/new` | New investigation — project shown as locked context |
| `/investigations/[id]` | Report: root cause, confidence, evidence citations, timeline, recommendations; shimmer skeleton while running |
| `/settings` | Account/theme |

---

## Configuration

`backend/.env` (see `.env.example`):

| Key | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL/Supabase |
| `JWT_SECRET` | Token signing |
| `CREDENTIALS_ENCRYPTION_KEY` | Fernet key for integration secrets |
| `LLM_ENABLED` / `GEMINI_API_KEY` / `GEMINI_MODEL` | Optional LLM assistance |
| `PROMETHEUS_URL` / `LOKI_URL` / `SHOPPULSE_API_URL` / `GITHUB_*` | Legacy env-global default target (no `project_id`) |

Frontend: `NEXT_PUBLIC_API_URL` (baked at build time).

---

## Running locally

```powershell
# Backend
cd backend
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m uvicorn src.main:app --port 8000

# Frontend
cd frontend
npm install
npm run dev            # http://localhost:3002

# ShopPulse demo stack
cd Dummy_Project
docker compose up -d
```

## Testing

```powershell
cd backend
.\.venv\Scripts\python -m pytest          # 284 tests
cd ../frontend
npx tsc --noEmit
```

---

## Security model

- Read-only integrations only; MCP tool allowlist enforced.
- Credentials: write-only API fields, Fernet-encrypted at rest, never in responses/logs.
- Per-user project isolation server-side; signed context tokens scope MCP connectors per investigation.
- LLM output is schema-validated and evidence-citation-filtered; cannot invent evidence or override deterministic scoring.
- Tailscale Funnel exposure of Prometheus/Loki is **demo-only** — endpoints are unauthenticated and publicly reachable.

## Known limitations

- Dashboard metric charts remain env-global/ShopPulse-specific (project-scoped metrics proxy is future work).
- `evaluate.py` scoring rules still contain ShopPulse metric-name checks (capability-based evaluation is Improvement 5).
- LLM hypothesis suggestions require `LLM_ENABLED=true` + valid Gemini key.
